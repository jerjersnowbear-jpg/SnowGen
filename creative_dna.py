"""Persistent creative rules and non-destructive, revision-checked application."""
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field
from mission import digest


class CreativeDNA(BaseModel):
    world: str = Field(default='', max_length=500)
    visual_style: str = Field(default='', max_length=500)
    continuity: str = Field(default='', max_length=500)
    restrictions: str = Field(default='', max_length=500)


class ApplyDNA(BaseModel):
    token: str = Field(default='', max_length=64)


def suffix(dna):
    labels = [('world', 'WORLD'), ('visual_style', 'VISUAL STYLE'),
              ('continuity', 'CONTINUITY'), ('restrictions', 'RESTRICTIONS')]
    rules = [label + ': ' + dna.get(key, '').strip() for key, label in labels if dna.get(key, '').strip()]
    return '\n\nCREATIVE DNA:\n' + '\n'.join(rules) if rules else ''


def proposed_prompt(s, dna):
    prompt = s['prompt']
    cast = s.get('cast_suffix', '')
    old = s.get('dna_suffix', '')
    if cast and prompt.endswith(cast):
        prompt = prompt[:-len(cast)]
    else:
        cast = ''
    if old and prompt.endswith(old):
        prompt = prompt[:-len(old)]
    new = suffix(dna)
    return prompt + new + cast, new


def plan(p, jobs):
    dna = CreativeDNA.model_validate(p.get('creative_dna') or {}).model_dump()
    active = {j.get('scene') for j in jobs if j['project'] == p['id'] and j['status'] in ('queued', 'running')}
    exporting = None in active
    items = []
    for s in p['scenes']:
        prompt, new = proposed_prompt(s, dna)
        if prompt == s['prompt']:
            status = 'current'
        elif s['id'] in active or exporting:
            status = 'active'
        elif s.get('approved'):
            status = 'protected'
        elif len(prompt) > 4000:
            status = 'too_long'
        else:
            status = 'apply'
        items.append({'id': s['id'], 'title': s['title'], 'status': status,
                      'prompt_length': len(prompt), 'runway_length_warning': len(prompt) > 1000,
                      'invalidates_clip': bool(s.get('clip')) and status == 'apply'})
    report = {'dna': dna, 'scenes': items}
    report['token'] = digest({'project': p, 'report': report, 'active': sorted(str(x) for x in active)})
    return report


def register(app, a):
    lock, db, get, put, rows = (a[k] for k in ('LOCK', 'db', 'get', 'put', 'all_rows'))

    @app.get('/api/projects/{pid}/dna')
    def get_dna(pid: str):
        with lock, db() as c:
            p = get('projects', pid, c)
            return plan(p, rows('jobs', c))

    @app.put('/api/projects/{pid}/dna')
    def set_dna(pid: str, dna: CreativeDNA):
        with lock, db() as c:
            p = get('projects', pid, c)
            p['creative_dna'] = dna.model_dump()
            put('projects', p, c)
            return plan(p, rows('jobs', c))

    @app.post('/api/projects/{pid}/dna/apply')
    def apply(pid: str, body: ApplyDNA):
        with lock, db() as c:
            p = get('projects', pid, c)
            report = plan(p, rows('jobs', c))
            if report['token'] != body.token:
                raise HTTPException(409, 'Creative DNA or production changed. Review again.')
            targets = {s['id'] for s in report['scenes'] if s['status'] == 'apply'}
            for s in p['scenes']:
                if s['id'] not in targets:
                    continue
                prompt, new = proposed_prompt(s, report['dna'])
                s.update(prompt=prompt, dna_suffix=new, revision=s['revision']+1, clip=None, approved=False)
                s.pop('timeline_edit', None)
            if targets:
                p['export'] = None
                put('projects', p, c)
            return {'applied': len(targets), 'report': plan(p, rows('jobs', c))}
