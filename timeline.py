"""Non-destructive timeline, clip ingest and media QA (v0.3)."""
import copy, json, math, re, subprocess, tempfile
from pathlib import Path
from typing import Literal
from fastapi import HTTPException, UploadFile, File
from pydantic import BaseModel, Field, model_validator

FPS=24
class Edit(BaseModel):
    start: float=Field(default=0,ge=0,le=20)
    end: float=Field(gt=0,le=20)
    transition: Literal['cut','fade','dissolve']='cut'
    overlap: float=Field(default=.5,ge=.125,le=2)
    gain: int=Field(default=100,ge=0,le=200)
    framing: Literal['fit','fill']='fit'
    zoom: float=Field(default=1,ge=1,le=2)
    @model_validator(mode='after')
    def check(self):
        if not all(math.isfinite(v) for v in (self.start,self.end,self.overlap,self.zoom)) or self.end-self.start<.5: raise ValueError('Keep at least 0.5 seconds of footage.')
        return self
class Settings(BaseModel):
    captions: Literal['sidecar','clean','bold','minimal']='sidecar'
class Order(BaseModel):
    ids:list[str]=Field(max_length=120)

def frames(x): return round(x*FPS)
def seconds(n): return n/FPS

def plan(scenes):
    result=[]; cursor=0
    for s in scenes:
        e=s.get('timeline_edit') or {}
        # An edit is tied to a particular take. New takes cannot inherit stale trim points.
        if not s.get('clip') or e.get('clip')!=s.get('clip'): e={}
        start=frames(e.get('start',0)); end=min(frames(s['duration']),frames(e.get('end',s['duration'])))
        length=end-start
        if length<12: raise ValueError('Clip trim is shorter than 0.5 seconds.')
        transition=e.get('transition','cut'); overlap=0
        if result and transition!='cut':
            overlap=min(frames(e.get('overlap',.5)),length//2,result[-1]['frames']//2)
        offset=cursor-overlap
        result.append(dict(id=s['id'],clip=s.get('clip'),title=s['title'],narration=s['narration'],source_start=seconds(start),source_end=seconds(end),frames=length,duration=seconds(length),overlap=seconds(overlap),start=seconds(offset),end=seconds(offset+length),transition=transition if overlap else 'cut',gain=e.get('gain',100),framing=e.get('framing','fit'),zoom=e.get('zoom',1)))
        cursor=offset+length
    return {'clips':result,'duration':seconds(cursor)}

def probe(path):
    r=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,timeout=30,check=True)
    return json.loads(r.stdout)

def stamp(t,ass=False):
    n=round(t*(100 if ass else 1000)); base=100 if ass else 1000
    h=n//(3600*base);m=n//(60*base)%60;s=n//base%60;f=n%base
    return f'{h}:{m:02}:{s:02}.{f:02}' if ass else f'{h:02}:{m:02}:{s:02},{f:03}'

def cues(items):
    for i,c in enumerate(items):
        start=c['start']+c['overlap']/2
        end=c['end']-(items[i+1]['overlap']/2 if i+1<len(items) else 0)
        if c['narration'].strip(): yield start,end,c['narration'].strip()

def captions(items,out,style,w,h):
    import textwrap
    cc=list(cues(items));out.with_suffix('.srt').write_text('\n\n'.join(f'{i}\n{stamp(a)} --> {stamp(b)}\n{t.replace(chr(13), " ")}' for i,(a,b,t) in enumerate(cc,1))+'\n',encoding='utf-8')
    if style=='sidecar' or not cc:return None
    size=max(26,round(min(w,h)*(.063 if style=='bold' else .05 if style=='clean' else .038)))
    color='&H0000E7FF' if style=='bold' else '&H00FFFFFF'
    header=f'''[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,{size},{color},&H00FFFFFF,&H00000000,&H80000000,{-1 if style=='bold' else 0},0,0,0,100,100,0,0,1,3,1,2,{int(w*.07)},{int(w*.07)},{int(h*.10)},1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'''
    lines=[]
    for a,b,t in cc:
        t=t.replace('\\','／').replace('{','(').replace('}',')')
        t='\\N'.join(textwrap.wrap(' '.join(t.split()),width=max(15,int(w*.8/(size*.57)))))
        lines.append(f'Dialogue: 0,{stamp(a,True)},{stamp(b,True)},Default,,0,0,0,,{t}')
    return header+'\n'.join(lines)+'\n'

def render(j,out,a):
    p=plan(j['snapshot']);items=p['clips']; w,h=a['dims'](j['aspect']);ff=a['ff']; path=a['path']; style=(j.get('timeline_settings') or {}).get('captions','sidecar')
    with tempfile.TemporaryDirectory(prefix='snowgen-edit-',dir=a['MEDIA']) as d:
        root=Path(d); prev=None; total=0
        for i,c in enumerate(items):
            dest=root/f'clip{i}.mp4'; z=c['zoom']; sw=round(w*z/2)*2;sh=round(h*z/2)*2
            geom=(f'scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={w}:{h}' if c['framing']=='fill' else f'scale={sw}:{sh}:force_original_aspect_ratio=decrease,pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2,crop={w}:{h}')
            ff('-ss',c['source_start'],'-i',path(c['clip']),'-t',c['duration'],'-vf',geom+',setsar=1,fps=24,format=yuv420p','-af',f'volume={c["gain"]/100},aresample=48000,apad','-c:v','libx264','-preset','ultrafast','-crf','21','-c:a','aac','-ac','2','-ar','48000',dest)
            if prev is None:prev=dest;total=c['duration'];continue
            merged=root/f'merged{i}.mp4'; overlap=c['overlap']
            if overlap:
                effect='fadeblack' if c['transition']=='fade' else 'fade'
                fc=f'[0:v]format=yuv444p,setpts=PTS-STARTPTS,fps=24[v0];[1:v]format=yuv444p,setpts=PTS-STARTPTS,fps=24[v1];[v0][v1]xfade=transition={effect}:duration={overlap}:offset={total-overlap}[v];[0:a][1:a]acrossfade=d={overlap}:c1=tri:c2=tri[a]'
            else:fc='[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]'
            total+=c['duration']-overlap
            ff('-i',prev,'-i',dest,'-filter_complex_threads','1','-filter_complex',fc,'-map','[v]','-map','[a]','-t',total,'-c:v','libx264','-preset','ultrafast','-crf','21','-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-ac','2',merged)
            prev.unlink();dest.unlink();prev=merged
        ass=captions(items,out,style,w,h); mix=j.get('audio_mix'); args=['-i',prev]; filters=[]; mapping=['-map','0:v','-map','0:a']; codecs=['-c:v','copy','-c:a','copy']
        if mix and mix.get('file'):
            args+=['-stream_loop','-1','-i',path(mix['file'])]; length=p['duration']
            filters.append(f'[0:a]volume={mix["dialogue"]/100}[a];[1:a]volume={mix["volume"]/100},afade=t=in:st=0:d=0.4,afade=t=out:st={max(0,length-.5)}:d=0.5[b];[a][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[m]');mapping=['-map','0:v','-map','[m]'];codecs=['-c:v','copy','-c:a','aac']
        if ass:
            (root/'captions.ass').write_text(ass,encoding='utf-8');args+=['-vf','ass=captions.ass'];codecs[1]='libx264';codecs+=['-preset','fast','-crf','20']
        if filters: args+=['-filter_complex_threads','1','-filter_complex',';'.join(filters)]
        cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-threads','2',*map(str,args+mapping+codecs+['-t',p['duration'],'-movflags','+faststart',out])]
        r=subprocess.run(cmd,cwd=root,capture_output=True,timeout=300)
        if r.returncode: raise RuntimeError(r.stderr.decode(errors='replace')[-900:])

def qa(file):
    m=probe(file);v=next((s for s in m['streams'] if s['codec_type']=='video'),None);audio=any(s['codec_type']=='audio' for s in m['streams']); duration=float(m['format']['duration']); warnings=[]
    if not v:raise ValueError('No video stream')
    r=subprocess.run(['ffmpeg','-v','error','-threads','2','-i',str(file),'-t','20','-vf','fps=2,scale=64:36,format=gray','-an','-f','rawvideo','-'],capture_output=True,timeout=45,check=True)
    size=64*36;f=[r.stdout[i:i+size] for i in range(0,len(r.stdout)-size+1,size)];dark=sum(sum(x)/size<18 for x in f);static=sum(sum(abs(a-b) for a,b in zip(x,y))/size<1.5 for x,y in zip(f,f[1:]));
    if f and dark/len(f)>.25:warnings.append('More than 25% of sampled frames are very dark.')
    if len(f)>2 and static/(len(f)-1)>.8:warnings.append('Low motion across most sampled frames; may be intentional.')
    if not audio:warnings.append('No audio stream detected.')
    return {'duration':duration,'width':v['width'],'height':v['height'],'codec':v['codec_name'],'audio_stream':audio,'sampled_frames':len(f),'dark_frames':dark,'low_motion_pairs':static,'warnings':warnings,'method':'2 fps luminance sampling, first 20 seconds; no semantic or identity verification.'}

def register(app,a):
    lock,db,get,put,find,path,uid=a['LOCK'],a['db'],a['get'],a['put'],a['find_scene'],a['path'],a['uid']
    @app.get('/api/projects/{pid}/timeline')
    def timeline(pid:str):
        with lock,db() as c:p=get('projects',pid,c);return plan(p['scenes'])
    @app.put('/api/projects/{pid}/timeline/settings')
    def settings(pid:str,b:Settings):
        with lock,db() as c:
            p=get('projects',pid,c);p['timeline_settings']=b.model_dump();p['export']=None;put('projects',p,c);return p
    @app.put('/api/projects/{pid}/timeline/order')
    def order(pid:str,b:Order):
        with lock,db() as c:
            p=get('projects',pid,c);mapping={s['id']:s for s in p['scenes']}
            if len(b.ids)!=len(mapping) or set(b.ids)!=set(mapping):raise HTTPException(409,'Timeline changed or order contains missing/duplicate scenes.')
            p['scenes']=[mapping[i] for i in b.ids];p['export']=None;put('projects',p,c);return p
    @app.put('/api/projects/{pid}/scenes/{sid}/timeline')
    def edit(pid:str,sid:str,b:Edit):
        with lock,db() as c:
            p=get('projects',pid,c);s=find(p,sid)
            if not s['clip']:raise HTTPException(409,'Generate or import a clip first.')
            if b.end>s['duration']:raise HTTPException(400,'Trim exceeds source duration.')
            s['timeline_edit']=dict(b.model_dump(),clip=s['clip']);p['export']=None;put('projects',p,c);return s
    @app.get('/api/projects/{pid}/scenes/{sid}/qa')
    def inspect(pid:str,sid:str):
        with lock,db() as c:
            s=find(get('projects',pid,c),sid)
            if not s['clip']:raise HTTPException(409,'Generate or import a clip first.')
            file=path(s['clip'])
        try:return qa(file)
        except (ValueError,KeyError,subprocess.SubprocessError,OSError):raise HTTPException(400,'Media inspection failed. Verify FFmpeg and the source clip.')
    @app.post('/api/projects/{pid}/scenes/{sid}/import-video')
    def ingest(pid:str,sid:str,file:UploadFile=File(...)):
        with lock,db() as c:
            p=get('projects',pid,c);s=copy.deepcopy(find(p,sid));aspect=p['aspect']
        raw=a['MEDIA']/(uid()+'.upload');out=a['MEDIA']/(uid()+'.mp4');saved=False
        try:
            with raw.open('wb') as f:
                count=0
                while chunk:=file.file.read(1024*1024):
                    count+=len(chunk)
                    if count>60_000_000:raise HTTPException(413,'Video upload limit is 60 MB.')
                    f.write(chunk)
            m=probe(raw); duration=float(m['format']['duration'])
            if not math.isfinite(duration) or duration<2 or duration>20:raise HTTPException(400,'Import clips between 2 and 20 seconds.')
            length=min(20,int(duration));w,h=a['dims'](aspect);audio=any(x['codec_type']=='audio' for x in m['streams']);args=['-i',raw]+([] if audio else ['-f','lavfi','-i','anullsrc=r=48000:cl=stereo'])
            a['ff'](*args,'-map','0:v:0','-map','0:a:0' if audio else '1:a:0','-t',length,'-vf',f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,tpad=stop_mode=clone:stop_duration=1','-af','apad','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-ac','2','-movflags','+faststart',out)
            with lock,db() as c:
                p=get('projects',pid,c);current=find(p,sid)
                if current!=s or p['aspect']!=aspect or any(j['project']==pid and j['scene']==sid and j['status'] in ('queued','running') for j in a['all_rows']('jobs',c)):raise HTTPException(409,'Scene changed or has an active generation job.')
                current.update(clip=out.name,duration=length,approved=False,revision=s['revision']+1);current.pop('timeline_edit',None);p['export']=None;put('projects',p,c)
            saved=True;return current
        except (ValueError,KeyError,RuntimeError,subprocess.SubprocessError,OSError):raise HTTPException(400,'Could not decode video; verify FFmpeg and media format.')
        finally:
            raw.unlink(missing_ok=True)
            if not saved:out.unlink(missing_ok=True)
