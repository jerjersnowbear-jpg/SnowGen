"""Mission Control: bounded, revision-aware local production planning."""
import hashlib
import json
import math
import os
import subprocess
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
import timeline


class MissionPolicy(BaseModel):
    engine: Literal['local', 'comfy_video'] = 'local'
    max_attempts: int = Field(default=2, ge=1, le=3)
    token: str = Field(default='', max_length=64)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def inspect_clip(scene, aspect, resolve, probe=timeline.probe):
    """Conservative technical checks; never claim artistic or identity approval."""
    if not scene.get('clip'):
        return ['missing_clip']
    try:
        info = probe(resolve(scene['clip']))
        video = next((s for s in info['streams'] if s.get('codec_type') == 'video'), None)
        if not video:
            return ['no_video']
        duration = float(info['format']['duration'])
        w, h = int(video['width']), int(video['height'])
        expected = {'9:16': 9/16, '16:9': 16/9, '1:1': 1}[aspect]
        issues = []
        if not math.isfinite(duration) or abs(duration - scene['duration']) > max(.25, scene['duration']*.04):
            issues.append('duration_mismatch')
        if w <= 0 or h <= 0 or abs(w/h-expected) > .025:
            issues.append('aspect_mismatch')
        return issues
    except HTTPException as e:
        return ['missing_media'] if e.status_code == 404 else ['invalid_media']
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return ['unreadable_media']


def mission_plan(project, jobs, policy, caps, resolve, probe=timeline.probe):
    relevant = [j for j in jobs if j['project'] == project['id']]
    result = []
    for s in project['scenes']:
        sj = [j for j in relevant if j.get('scene') == s['id']]
        attempts = sum(bool(j.get('mission_repair')) and (j.get('snapshot') or {}).get('revision') == s['revision']
                       and j['status'] != 'cancelled' for j in sj)
        active = any(j['status'] in ('queued', 'running') for j in sj)
        issues = [] if active else inspect_clip(s, project['aspect'], resolve, probe)
        reason = ''
        if active:
            stage = 'rendering'
        elif s.get('approved'):
            stage = 'review_required' if issues else 'approved'
            if issues:
                reason = 'Approved footage is protected. Revoke approval manually before repair.'
        elif not issues:
            stage = 'human_review'
            reason = 'Technical checks passed; creative approval remains human.'
        elif attempts >= policy.max_attempts:
            stage = 'retry_limit'
            reason = 'Repair limit reached for this scene revision.'
        elif not caps.get('local') or (policy.engine == 'comfy_video' and (
                not caps.get('comfy_video') or not s['prompt'].strip() or
                (s.get('image') and not os.getenv('COMFY_VIDEO_IMAGE_NODE')))):
            stage = 'engine_blocked'
            reason = 'Selected engine is not configured or cannot accept this scene.'
        else:
            stage = 'repairable'
            reason = 'Queue the selected engine; no automatic paid-provider fallback.'
        result.append({'id': s['id'], 'title': s['title'], 'revision': s['revision'],
                       'stage': stage, 'issues': issues, 'attempts': attempts, 'reason': reason})
    counts = {k: sum(x['stage'] == k for x in result) for k in (
        'rendering', 'approved', 'human_review', 'review_required', 'retry_limit', 'engine_blocked', 'repairable')}
    exporting = any(j['engine'] == 'export' and j['status'] in ('queued', 'running') for j in relevant)
    return {'scenes': result, 'counts': counts, 'engine': policy.engine, 'estimated_provider_cents': 0,
            'ready_to_export': bool(result) and counts['approved'] == len(result) and not exporting,
            'exporting': exporting, 'method': 'Technical metadata checks only; not semantic AI review.'}


def register(app, a):
    lock, db, get, put, rows, queue = (a[k] for k in ('LOCK', 'db', 'get', 'put', 'all_rows', 'queue'))

    def snapshot(pid, c):
        p = get('projects', pid, c)
        jobs = [j for j in rows('jobs', c) if j['project'] == pid]
        return p, jobs

    def fingerprint(p, jobs, policy, caps):
        return digest({'project': p, 'jobs': jobs, 'policy': policy.model_dump(exclude={'token'}), 'caps': caps})

    def prepare(pid, policy):
        with lock, db() as c:
            p, jobs = snapshot(pid, c)
            caps = a['caps']()
        report = mission_plan(p, jobs, policy, caps, a['path'])
        state = fingerprint(p, jobs, policy, caps)
        report['token'] = digest({'state': state, 'report': report})
        return report, state

    @app.post('/api/projects/{pid}/mission/preview')
    def preview(pid: str, policy: MissionPolicy):
        return prepare(pid, policy)[0]

    @app.post('/api/projects/{pid}/mission/advance')
    def advance(pid: str, policy: MissionPolicy):
        report, state = prepare(pid, policy)
        if report['token'] != policy.token:
            raise HTTPException(409, 'Mission changed. Preview again.')
        with lock, db() as c:
            p, jobs = snapshot(pid, c)
            if fingerprint(p, jobs, policy, a['caps']()) != state:
                raise HTTPException(409, 'Production changed during inspection. Preview again.')
            if report['exporting']:
                raise HTTPException(409, 'An export is active.')
            if report['ready_to_export']:
                j = queue(c, p, None, 'export')
                return {'action': 'export', 'jobs': [j['id']], 'cost': 0}
            targets = {s['id']: s for s in p['scenes']}
            queued = []
            for item in report['scenes']:
                if item['stage'] != 'repairable':
                    continue
                s = targets[item['id']]
                j = queue(c, p, s, policy.engine)
                j['mission_repair'] = True
                put('jobs', j, c)
                queued.append(j['id'])
            return {'action': 'repair' if queued else 'review', 'jobs': queued, 'cost': 0}

    @app.get('/api/projects/{pid}/mission/provenance')
    def provenance(pid: str):
        with lock, db() as c:
            p, jobs = snapshot(pid, c)
        records = []
        for s in p['scenes']:
            if not s.get('clip'):
                continue
            name = s['clip']
            sources = [j for j in jobs if j.get('output') == name and j.get('scene') == s['id'] and j['status'] == 'done']
            records.append({'scene': s['id'], 'title': s['title'], 'revision': s['revision'],
                            'clip': name, 'approved': s['approved'], 'sha256': file_digest(a['path'](name)),
                            'source': sources[0]['engine'] if sources else 'imported_or_unknown',
                            'job': sources[0]['id'] if sources else None})
        output = p.get('export')
        manifest = {'schema': 'snowgen-provenance-v1', 'project': pid, 'title': p['title'],
                    'scene_records': records,
                    'export': {'file': output, 'sha256': file_digest(a['path'](output))} if output else None,
                    'note': 'Local integrity manifest, not a signed authenticity or copyright certificate.'}
        manifest['manifest_sha256'] = digest(manifest)
        return manifest
