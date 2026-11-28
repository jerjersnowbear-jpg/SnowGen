"""Additive v0.2 API. Existing projects and job records remain compatible."""
import copy, json, os
from fastapi import HTTPException, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel, Field
from typing import Literal
from director import Brief, make_plan, inspect_project

class ApplyPlan(BaseModel):
    brief: Brief
    mode: Literal['append','replace']='append'
class Batch(BaseModel):
    engine: Literal['local','runway','comfy','comfy_video']='local'
    scope: Literal['missing','unapproved','all']='missing'
    confirm_paid: bool=False
class Mix(BaseModel):
    file: str|None=None
    volume: int=Field(default=20,ge=0,le=100)
    dialogue: int=Field(default=100,ge=0,le=100)
class Cast(BaseModel):
    ids: list[str]=Field(max_length=12)
    apply_reference: bool=False
class Restore(BaseModel):
    job: str
class Duplicate(BaseModel):
    title: str=Field(min_length=1,max_length=100)
class CharacterEdit(BaseModel):
    name: str=Field(min_length=1,max_length=100)
    description: str=Field(max_length=3000)
    image: str|None=None

def register(app,a):
    db,lock,get,put,rows,scene,uid,path,find,queue,totals=(a[k] for k in ('db','LOCK','get','put','all_rows','scene','uid','path','find_scene','queue','totals'))
    def busy(c,pid,sid=None):
        return any(j['project']==pid and (sid is None or j['scene']==sid) and j['status'] in ('queued','running') for j in rows('jobs',c))
    def getp(pid):
        with lock,db() as c: return get('projects',pid,c)
    @app.post('/api/projects/{pid}/director')
    def director(pid:str,b:ApplyPlan):
        p=getp(pid)
        try: shots=make_plan(b.brief,p['characters'])
        except ValueError as e: raise HTTPException(400,str(e))
        with lock,db() as c:
            current=get('projects',pid,c)
            if current!=p: raise HTTPException(409,'Project changed while planning; retry.')
            if b.mode=='replace' and busy(c,pid): raise HTTPException(409,'Wait for active jobs or cancel queued jobs before replacing the storyboard.')
            new=[scene(x.title,x.prompt,x.narration,x.duration) for x in shots]
            if b.brief.narration and a['caps']()['voice']:
                for s in new: s['voice']=True
            if b.mode=='replace': p['scenes']=new
            else: p['scenes']+=new
            p['brief']=b.brief.model_dump();p['export']=None;put('projects',p,c);return p
    @app.get('/api/projects/{pid}/inspector')
    def inspector(pid:str): return inspect_project(getp(pid))
    @app.post('/api/projects/{pid}/batch')
    def batch(pid:str,b:Batch):
        if b.engine=='runway' and not b.confirm_paid: raise HTTPException(400,'Explicit confirmation required for paid batch.')
        with lock,db() as c:
            p=get('projects',pid,c)
            def missing(s): return not s['image'] if b.engine=='comfy' else not s['clip']
            targets=[s for s in p['scenes'] if not busy(c,pid,s['id']) and (b.scope=='all' or (b.scope=='missing' and missing(s)) or (b.scope=='unapproved' and not s['approved']))]
            # SQLite context rolls back all inserts on any validation/cap failure.
            jobs=[queue(c,p,s,b.engine) for s in targets]
            return {'queued':len(jobs),'cost':sum(j['cost'] for j in jobs),'jobs':[j['id'] for j in jobs]}
    @app.post('/api/projects/{pid}/scenes/{sid}/cast')
    def cast(pid:str,sid:str,b:Cast):
        with lock,db() as c:
            p=get('projects',pid,c);s=find(p,sid)
            if busy(c,pid,sid): raise HTTPException(409,'Scene is rendering.')
            ids=list(dict.fromkeys(b.ids)); selected=[x for x in p['characters'] if x['id'] in ids]
            if len(selected)!=len(ids): raise HTTPException(400,'Unknown character.')
            # Keep a stable base prompt and replace the previous suffix rather than duplicating it.
            old=s.get('cast_suffix','');base=s['prompt'];base=base[:-len(old)] if old and base.endswith(old) else base
            suffix='\n\nCAST CONTINUITY:\n'+'\n'.join(x['name']+': '+x['description'] for x in selected) if selected else ''
            if len(base+suffix)>4000: raise HTTPException(400,'Character descriptions exceed the scene prompt limit.')
            image=s['image']
            if b.apply_reference:
                if len(selected)!=1 or not selected[0]['image']: raise HTTPException(400,'Select exactly one character with a reference image.')
                image=selected[0]['image'];path(image)
            s.update(cast=ids,cast_suffix=suffix,prompt=base+suffix,image=image,revision=s['revision']+1,clip=None,approved=False);p['export']=None;put('projects',p,c);return s
    @app.put('/api/projects/{pid}/characters/{cid}')
    def edit_character(pid:str,cid:str,b:CharacterEdit):
        if b.image:
            if not b.image.endswith('.png'): raise HTTPException(400,'Expected image.')
            path(b.image)
        with lock,db() as c:
            p=get('projects',pid,c);ch=next((x for x in p['characters'] if x['id']==cid),None)
            if not ch: raise HTTPException(404,'Character not found.')
            ch.update(**b.model_dump());put('projects',p,c);return ch
    @app.get('/api/projects/{pid}/scenes/{sid}/takes')
    def takes(pid:str,sid:str):
        with lock,db() as c:
            p=get('projects',pid,c);find(p,sid)
            return [{'id':j['id'],'engine':j['engine'],'created':j['created'],'output':j['output'],'title':j['snapshot']['title'],'revision':j['snapshot']['revision']} for j in rows('jobs',c) if j['project']==pid and j['scene']==sid and j['status']=='done' and (j.get('output') or '').endswith('.mp4')]
    @app.post('/api/projects/{pid}/scenes/{sid}/restore')
    def restore(pid:str,sid:str,b:Restore):
        with lock,db() as c:
            p=get('projects',pid,c);s=find(p,sid);j=get('jobs',b.job,c)
            if busy(c,pid,sid): raise HTTPException(409,'Scene is rendering.')
            if j['project']!=pid or j['scene']!=sid or j['status']!='done' or not (j.get('output') or '').endswith('.mp4'): raise HTTPException(400,'Invalid take.')
            path(j['output']);rev=s['revision']+1; snap=copy.deepcopy(j['snapshot']);s.clear();s.update(snap,id=sid,revision=rev,clip=j['output'],approved=False);p['export']=None;put('projects',p,c);return s
    @app.post('/api/projects/{pid}/duplicate')
    def duplicate(pid:str,b:Duplicate):
        with lock,db() as c:
            p=get('projects',pid,c);new=copy.deepcopy(p);new.update(id=uid(),title=b.title,export=None,created=a['time'].time(),budget=0)
            remap={ch['id']:uid() for ch in new['characters']}
            for ch in new['characters']: ch['id']=remap[ch['id']]
            for s in new['scenes']:
                s.update(id=uid(),revision=0,clip=None,approved=False,cast=[remap[x] for x in s.get('cast',[]) if x in remap])
            put('projects',new,c);return new
    @app.post('/api/audio')
    def upload_audio(file:UploadFile=File(...)):
        from pathlib import Path
        import subprocess
        b=file.file.read(40_000_001)
        if len(b)>40_000_000: raise HTTPException(413,'Audio upload limit is 40 MB.')
        raw=a['MEDIA']/(uid()+'.upload');out=a['MEDIA']/(uid()+'.wav')
        try:
            raw.write_bytes(b)
            # Normalize and cap at ten minutes to bound disk use.
            a['ff']('-i',raw,'-map','0:a:0','-vn','-t','600','-ac','2','-ar','48000','-c:a','pcm_s16le',out)
            return {'name':out.name}
        except (RuntimeError,OSError,subprocess.TimeoutExpired):
            out.unlink(missing_ok=True);raise HTTPException(400,'Could not decode an audio track; install FFmpeg and upload valid audio.')
        finally: raw.unlink(missing_ok=True)
    @app.put('/api/projects/{pid}/mix')
    def mix(pid:str,b:Mix):
        if b.file:
            if not b.file.endswith('.wav'): raise HTTPException(400,'Expected normalized WAV.')
            path(b.file)
        with lock,db() as c:
            p=get('projects',pid,c);p['audio_mix']=b.model_dump() if b.file else None;p['export']=None;put('projects',p,c);return p
    @app.get('/api/projects/{pid}/manifest')
    def manifest(pid:str):
        p=getp(pid);data={'schema':'snowgen-production-v2','project':p,'inspection':inspect_project(p)}
        return Response(json.dumps(data,indent=2,ensure_ascii=False),media_type='application/json',headers={'Content-Disposition':'attachment; filename="snowgen-production.json"'})
