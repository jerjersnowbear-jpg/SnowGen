"""Routing, offline diagnostics, and portable project packages."""
import copy, hashlib, json, os, re, shutil, subprocess, tempfile, zipfile, time
from pathlib import Path
from typing import Literal
from fastapi import HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field, ValidationError
import timeline
from creative_dna import CreativeDNA

class Route(BaseModel):
    mode: Literal['draft','local_ai','cinema']='local_ai'
    scope: Literal['missing','unapproved','all']='missing'
    allow_paid: bool=False
    allow_draft: bool=False
    token: str|None=None

class PortableScene(BaseModel):
    id: str=Field(pattern=r'^[a-f0-9]{32}$')
    title: str=Field(min_length=1,max_length=120)
    prompt: str=Field(max_length=4000)
    narration: str=Field(max_length=1000)
    duration: int=Field(ge=2,le=20)
    image: str|None=None
    clip: str|None=None
    voice: bool=False
    cast: list[str]=Field(default_factory=list,max_length=120)
    cast_suffix: str=Field(default='',max_length=4000)
    dna_suffix: str=Field(default='',max_length=4000)
    timeline_edit: timeline.Edit|None=None

class PortableCharacter(BaseModel):
    id: str=Field(pattern=r'^[a-f0-9]{32}$')
    name: str=Field(min_length=1,max_length=100)
    description: str=Field(max_length=3000)
    image: str|None=None

class PortableMix(BaseModel):
    file: str
    volume: int=Field(ge=0,le=100)
    dialogue: int=Field(ge=0,le=100)

class PortableProject(BaseModel):
    title: str=Field(min_length=1,max_length=100)
    aspect: Literal['9:16','16:9','1:1']
    scenes: list[PortableScene]=Field(max_length=120)
    characters: list[PortableCharacter]=Field(max_length=120)
    creative_dna: CreativeDNA|None=None
    audio_mix: PortableMix|None=None
    timeline_settings: timeline.Settings|None=None

MAX_BYTES=300_000_000
MEDIA_RE=re.compile(r'[a-f0-9]{32}\.(png|mp4|wav)')

def portable_refs(p):
    refs=set()
    def add(n,ext):
        if n is None:return
        if not MEDIA_RE.fullmatch(n) or not n.endswith(ext):raise ValueError('Invalid media reference')
        refs.add(n)
    for s in p.scenes: add(s.image,'.png');add(s.clip,'.mp4')
    for ch in p.characters:add(ch.image,'.png')
    if p.audio_mix:add(p.audio_mix.file,'.wav')
    return refs

def register(app,a):
    lock,db,get,put,rows,uid,queue,totals=(a[k] for k in ('LOCK','db','get','put','all_rows','uid','queue','totals'))
    def routing(c,p,b):
        cap=a['caps'](); remaining=p['budget']-totals(p['id'],c);cost=0; result=[]
        active={j['scene'] for j in rows('jobs',c) if j['project']==p['id'] and j['status'] in ('queued','running')}
        for s in p['scenes']:
            if s['id'] in active or (b.scope=='missing' and s['clip']) or (b.scope=='unapproved' and s['approved']):continue
            runway=bool(cap['runway'] and b.allow_paid and p['aspect']!='1:1' and 2<=s['duration']<=10 and 0<len(s['prompt'].strip()) and len(s['prompt'])<=1000 and not s['image'])
            local_ai=bool(cap['comfy_video'] and cap['local'] and s['prompt'].strip() and (not s['image'] or os.getenv('COMFY_VIDEO_IMAGE_NODE')))
            choices={'draft':['local'],'local_ai':['comfy_video'],'cinema':['runway','comfy_video']}[b.mode].copy()
            if b.allow_draft and 'local' not in choices:choices.append('local')
            pick=None; price=0; reason='No eligible engine under current policy'
            for engine in choices:
                if engine=='runway' and runway:
                    from decimal import ROUND_CEILING
                    n=int((a['rate']()*s['duration']).to_integral_value(rounding=ROUND_CEILING))
                    if cost+n<=remaining:pick=engine;price=n;reason='Paid cinematic engine within remaining cap';break
                if engine=='comfy_video' and local_ai:pick=engine;reason='Configured local generative video';break
                if engine=='local' and cap['local']:pick=engine;reason='Motion board, not generative footage';break
            cost+=price;result.append(dict(id=s['id'],title=s['title'],revision=s['revision'],engine=pick,cost=price,reason=reason))
        report=dict(scenes=result,cost=cost,remaining=remaining,blocked=sum(x['engine'] is None for x in result))
        # Include project state and policy in the preview fingerprint; never authorize unreviewed changes.
        fingerprint=dict(report=report,project=p,policy=b.model_dump(exclude={'token'}))
        report['token']=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
        return report
    @app.post('/api/projects/{pid}/route/preview')
    def preview(pid:str,b:Route):
        with lock,db() as c:return routing(c,get('projects',pid,c),b)
    @app.post('/api/projects/{pid}/route/queue')
    def submit(pid:str,b:Route):
        with lock,db() as c:
            p=get('projects',pid,c);r=routing(c,p,b)
            if b.token!=r['token']:raise HTTPException(409,'Plan changed; preview it again.')
            if r['blocked']:raise HTTPException(409,'Resolve all blocked scenes before queuing.')
            targets={s['id']:s for s in p['scenes']}
            jobs=[queue(c,p,targets[x['id']],x['engine']) for x in r['scenes']]
            return {'queued':len(jobs),'cost':sum(j['cost'] for j in jobs),'jobs':[j['id'] for j in jobs]}
    @app.get('/api/diagnostics')
    def diagnostics():
        tools={x:bool(shutil.which(x)) for x in ('ffmpeg','ffprobe','espeak-ng','espeak','nvidia-smi')}
        gpu=[]
        if tools['nvidia-smi']:
            try:
                r=subprocess.run(['nvidia-smi','--query-gpu=name,memory.total,memory.free','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=5,check=True)
                for line in r.stdout.splitlines():
                    name,total,free=line.rsplit(',',2);gpu.append(dict(name=name.strip(),total_mib=int(total),free_mib=int(free)))
            except (OSError,subprocess.SubprocessError,ValueError):pass
        usage=shutil.disk_usage(a['DATA'])
        return {'tools':tools,'nvidia_gpus':gpu,'gpu_note':'NVIDIA only; no detected device does not prove absence of other GPUs.','cpu_threads':os.cpu_count(),'free_bytes':usage.free,'engines':a['caps'](),'version':'0.6.0'}
    @app.get('/api/projects/{pid}/package')
    def package(pid:str):
        with lock,db() as c:
            p=get('projects',pid,c);raw=copy.deepcopy(p)
            for s in raw['scenes']:
                if (s.get('timeline_edit') or {}).get('clip')!=s.get('clip'):s.pop('timeline_edit',None)
            try: model=PortableProject.model_validate(raw); refs=portable_refs(model)
            except (ValueError,ValidationError) as e:raise HTTPException(400,'Project exceeds portable format limits or has invalid metadata.') from e
            paths=[a['path'](n) for n in sorted(refs)]
            if sum(x.stat().st_size for x in paths)>MAX_BYTES:raise HTTPException(413,'Project exceeds 300 MB package limit.')
        fd,name=tempfile.mkstemp(suffix='.zip');os.close(fd)
        try:
            with zipfile.ZipFile(name,'w',compression=zipfile.ZIP_STORED) as z:
                z.writestr('project.json',json.dumps({'schema':'snowgen-portable-v1','project':model.model_dump()},ensure_ascii=False))
                for pth in paths:z.write(pth,'media/'+pth.name)
        except Exception:Path(name).unlink(missing_ok=True);raise
        return FileResponse(name,filename='SnowGen-project.zip',media_type='application/zip',background=BackgroundTask(Path(name).unlink,missing_ok=True))
    @app.post('/api/packages/import')
    def import_package(file:UploadFile=File(...)):
        # No extractall. Reject unexpected members, duplicates, traversal, and oversized archives.
        file.file.seek(0,2);size=file.file.tell();file.file.seek(0)
        if size>MAX_BYTES+2_000_000:raise HTTPException(413,'Package exceeds size limit.')
        written=[]
        try:
            with zipfile.ZipFile(file.file) as z:
                items=z.infolist();names=[i.filename for i in items]
                if len(items)>400 or len(set(names))!=len(names) or 'project.json' not in names or sum(i.file_size for i in items)>MAX_BYTES+2_000_000:raise ValueError('Invalid package bounds')
                if z.getinfo('project.json').file_size>1_000_000:raise ValueError('Metadata too large')
                doc=json.loads(z.read('project.json'))
                if doc.get('schema')!='snowgen-portable-v1':raise ValueError('Unknown format')
                model=PortableProject.model_validate(doc['project']);refs=portable_refs(model)
                if set(names)!={'project.json'}|{'media/'+n for n in refs}:raise ValueError('Unexpected or missing archive members')
                if len({s.id for s in model.scenes})!=len(model.scenes) or len({ch.id for ch in model.characters})!=len(model.characters):raise ValueError('Duplicate IDs')
                remap={n:uid()+Path(n).suffix for n in refs}
                for n,new in remap.items():
                    dest=a['MEDIA']/new;written.append(dest)
                    with z.open('media/'+n) as src,dest.open('xb') as dst:shutil.copyfileobj(src,dst,1024*1024)
                    if n.endswith('.png'):
                        from PIL import Image
                        with Image.open(dest) as im:
                            if im.format!='PNG' or im.width*im.height>30_000_000:raise ValueError('Invalid PNG')
                            im.verify()
                    else:
                        meta=timeline.probe(dest);types={x['codec_type'] for x in meta['streams']}
                        if (n.endswith('.mp4') and ('video' not in types or 'audio' not in types)) or (n.endswith('.wav') and types!={'audio'}):raise ValueError('Invalid media streams')
                p=model.model_dump();p.update(id=uid(),created=time.time(),budget=0,export=None)
                cast={ch['id']:uid() for ch in p['characters']}
                for ch in p['characters']:ch.update(id=cast[ch['id']],image=remap.get(ch['image']))
                for s in p['scenes']:
                    s.update(id=uid(),revision=0,approved=False,image=remap.get(s['image']),clip=remap.get(s['clip']),cast=[cast[x] for x in s['cast'] if x in cast])
                    if s['timeline_edit'] and s['clip']:s['timeline_edit']['clip']=s['clip']
                    else:s.pop('timeline_edit',None)
                if p['audio_mix']:p['audio_mix']['file']=remap[p['audio_mix']['file']]
                with lock,db() as c:put('projects',p,c)
                return p
        except (ValueError,KeyError,TypeError,AttributeError,OSError,zipfile.BadZipFile,RuntimeError,subprocess.SubprocessError,ValidationError) as e:
            for dest in written:dest.unlink(missing_ok=True)
            raise HTTPException(400,'Invalid or unsupported portable package.') from e
