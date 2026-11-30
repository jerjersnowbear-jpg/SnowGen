import os, json, uuid, sqlite3, threading, subprocess, shutil, time, copy, re
from pathlib import Path
from contextlib import asynccontextmanager
from decimal import Decimal, ROUND_CEILING
import httpx
from director import Brief, make_plan, inspect_project
from typing import Literal
import video_adapter
import timeline
from PIL import Image, ImageDraw, ImageFont, ImageOps
from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT=Path(__file__).parent; DATA=Path(os.environ.get('SNOWGEN_DATA', ROOT/'data')).resolve(); DATA.mkdir(parents=True,exist_ok=True)
MEDIA=DATA/'media'; MEDIA.mkdir(exist_ok=True); LOCK=threading.RLock(); DB=DATA/'studio.db'; STOP=threading.Event(); WORKER=None

def uid(): return uuid.uuid4().hex

def db():
 c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row; return c

def init():
 with db() as c:
  c.executescript('CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, data TEXT NOT NULL); CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL);')
  for j in all_rows('jobs',c):
   if j['status']=='running':
    paid=j.get('billable',False) or j.get('engine')=='runway'
    j.update(status='failed',recovery='billing_uncertain' if paid else 'interrupted',
             error='Interrupted. Provider may have billed; verify before retrying.' if paid else 'Interrupted before completion. Review and regenerate if needed.')
    put('jobs',j,c)

def all_rows(table,c): return [json.loads(r['data']) for r in c.execute(f'SELECT data FROM {table} ORDER BY rowid DESC')]
def put(table,obj,c): c.execute(f'INSERT INTO {table} VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',(obj['id'],json.dumps(obj)))
def get(table,id,c):
 r=c.execute(f'SELECT data FROM {table} WHERE id=?',(id,)).fetchone()
 if not r: raise HTTPException(404,'Not found')
 return json.loads(r['data'])
def path(name):
 if not re.fullmatch(r'[a-f0-9]{32}\.(png|mp4|wav|srt)',name): raise HTTPException(400,'Invalid media identifier')
 p=MEDIA/name
 if not p.is_file(): raise HTTPException(404,'Media not found')
 return p

def scene(title='New scene',prompt='',narration='',duration=5):
 return dict(id=uid(),title=title,prompt=prompt,narration=narration,duration=duration,image=None,clip=None,approved=False,revision=0,voice=False)
def project(title,aspect,budget,template):
 p=dict(id=uid(),title=title,aspect=aspect,budget=budget,characters=[],scenes=[],export=None,created=time.time())
 if template=='story':
  p['characters']=[{'id':uid(),'name':'Main character','description':'Define appearance, colors, personality and voice.','image':None}]
  p['scenes']=[scene('01 · The hook','Introduce the main character and setting.','Every adventure starts with a little curiosity.'),scene('02 · The challenge','Show a small problem and a visible reaction.','Something unexpected happened.'),scene('03 · The resolution','Resolve the challenge with a clear emotional payoff.','Together, they found a way.')]
 elif template=='ad': p['scenes']=[scene('The problem','Show the customer problem.'),scene('The product','Show the product in use.'),scene('The payoff','Show the benefit and a truthful call to action.')]
 else: p['scenes']=[scene()]
 return p

def dims(a): return {'9:16':(720,1280),'16:9':(1280,720),'1:1':(720,720)}[a]
def run(args,timeout=300):
 r=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
 if r.returncode: raise RuntimeError(r.stderr.decode(errors='replace')[:900])
def ff(*args): run(['ffmpeg','-hide_banner','-loglevel','error','-y','-threads','2',*map(str,args)])
def font(size):
 for f in ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf','C:/Windows/Fonts/arial.ttf','/System/Library/Fonts/Supplemental/Arial.ttf']:
  if Path(f).exists(): return ImageFont.truetype(f,size)
 return ImageFont.load_default(size=size)
def wrap(draw,t,f,width):
 lines=[]; line=''
 for word in t.split():
  for part in [word[i:i+32] for i in range(0,len(word),32)] or ['']:
   cand=(line+' '+part).strip()
   if line and draw.textlength(cand,font=f)>width: lines.append(line); line=part
   else: line=cand
 if line: lines.append(line)
 return lines

def art(s,a,out):
 w,h=dims(a); im=Image.new('RGB',(w,h)); d=ImageDraw.Draw(im)
 for y in range(h):
  t=y/h; d.line((0,y,w,y),fill=(int(13+18*t),int(27+31*t),int(49+37*t)))
 if s['image']:
  with Image.open(path(s['image'])) as src: im=ImageOps.fit(src.convert('RGB'),(w,h)); d=ImageDraw.Draw(im)
 else:
  d.polygon([(0,int(h*.70)),(int(w*.29),int(h*.36)),(int(w*.56),int(h*.65)),(int(w*.78),int(h*.28)),(w,int(h*.62)),(w,h),(0,h)],fill='#21425a')
  d.polygon([(0,int(h*.82)),(int(w*.34),int(h*.57)),(int(w*.57),int(h*.79)),(int(w*.85),int(h*.52)),(w,int(h*.70)),(w,h),(0,h)],fill='#142b43')
  d.ellipse((w*.76,h*.12,w*.88,h*.12+w*.12),fill='#78d7e6')
  d.text((w*.08,h*.08),'SNOWGEN  /  MOTION BOARD',font=font(max(18,int(w*.025))),fill='#9de9ed')
  f=font(int(w*.064)); lines=wrap(d,s['title'],f,w*.82)[:3]
  for i,l in enumerate(lines): d.text((w*.08,h*.23+i*f.size*1.25),l,font=f,fill='white')
  f=font(int(w*.031)); lines=wrap(d,s['prompt'],f,w*.82)[:5]
  for i,l in enumerate(lines): d.text((w*.08,h*.78+i*f.size*1.3),l,font=f,fill='#c2dbe7')
 im.save(out)

def normalize(src,out,a,duration,voice=None):
 w,h=dims(a); args=['-i',src]; args+=['-i',voice] if voice else ['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
 ff(*args,'-map','0:v:0','-map','1:a:0','-vf',f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,tpad=stop_mode=clone:stop_duration={duration}', '-af','apad','-t',duration,'-c:v','libx264','-preset','ultrafast','-crf','23','-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-ac','2','-movflags','+faststart',out)

def voice_for(s):
 if not s['voice'] or not s['narration'].strip(): return None
 exe=shutil.which('espeak-ng') or shutil.which('espeak')
 if not exe: raise RuntimeError('Install espeak-ng to enable local narration.')
 p=MEDIA/(uid()+'.wav'); run([exe,'-s','150','-w',str(p),s['narration']]); return p

def local_clip(s,a,out):
 img=MEDIA/(uid()+'.png'); raw=MEDIA/(uid()+'.mp4'); art(s,a,img); w,h=dims(a); v=None
 try:
  ff('-loop','1','-i',img,'-vf',f'scale={w*2}:{h*2},zoompan=z=min(zoom+0.0008\\,1.12):x=iw/2-iw/zoom/2:y=ih/2-ih/zoom/2:d=1:s={w}x{h}:fps=24','-t',s['duration'],'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',raw)
  v=voice_for(s); normalize(raw,out,a,s['duration'],v)
 finally:
  for p in (img,raw,v):
   if p: p.unlink(missing_ok=True)

def rate():
 try:
  r=Decimal(os.environ.get('RUNWAY_CENTS_PER_SECOND','0'))
  return r if r.is_finite() and r>0 else Decimal(0)
 except Exception: return Decimal(0)
def caps(): return {'local':bool(shutil.which('ffmpeg')),'voice':bool(shutil.which('espeak-ng') or shutil.which('espeak')),'runway':bool(os.getenv('RUNWAY_API_KEY')) and rate()>0,'runway_rate':str(rate()),'ollama':bool(os.getenv('OLLAMA_MODEL')),'comfy_video':video_adapter.configured(),'comfy':bool(os.getenv('COMFY_WORKFLOW') and Path(os.getenv('COMFY_WORKFLOW','')).is_file())}
def remote_runway(s,a,out):
 headers={'Authorization':'Bearer '+os.environ['RUNWAY_API_KEY'],'X-Runway-Version':'2024-11-06'}
 ratio={'9:16':'720:1280','16:9':'1280:720'}[a]; body={'model':'gen4.5','promptText':s['prompt'],'ratio':ratio,'duration':s['duration']}
 with httpx.Client(timeout=45,headers=headers) as c:
  r=c.post('https://api.dev.runwayml.com/v1/text_to_video',json=body); r.raise_for_status(); tid=r.json()['id']
  for _ in range(150):
   time.sleep(5); r=c.get('https://api.dev.runwayml.com/v1/tasks/'+tid); r.raise_for_status(); t=r.json()
   if t['status']=='SUCCEEDED':
    url=t['output'][0]; break
   if t['status'] in ('FAILED','CANCELED'): raise RuntimeError('Runway task '+t['status'])
  else: raise RuntimeError('Runway timed out; check provider dashboard before retrying.')
 raw=MEDIA/(uid()+'.mp4'); v=None
 try:
  with httpx.stream('GET',url,timeout=60,follow_redirects=True) as r:
   r.raise_for_status(); n=0
   with raw.open('wb') as f:
    for chunk in r.iter_bytes():
     n+=len(chunk)
     if n>150_000_000: raise RuntimeError('Provider output exceeds 150 MB')
     f.write(chunk)
  v=voice_for(s); normalize(raw,out,a,s['duration'],v)
 finally:
  raw.unlink(missing_ok=True)
  if v: v.unlink(missing_ok=True)

def comfy_image(s,a,out):
 workflow=json.loads(Path(os.environ['COMFY_WORKFLOW']).read_text()); node=os.environ.get('COMFY_PROMPT_NODE','6'); workflow[node]['inputs']['text']=s['prompt']; base=os.environ.get('COMFY_URL','http://127.0.0.1:8188').rstrip('/')
 with httpx.Client(timeout=30) as c:
  r=c.post(base+'/prompt',json={'prompt':workflow,'client_id':uid()}); r.raise_for_status(); pid=r.json()['prompt_id']
  for _ in range(150):
   time.sleep(4); r=c.get(base+'/history/'+pid); r.raise_for_status(); data=r.json().get(pid)
   if data:
    for value in data.get('outputs',{}).values():
     if value.get('images'):
      item=value['images'][0]; r=c.get(base+'/view',params={k:item[k] for k in ['filename','subfolder','type'] if k in item}); r.raise_for_status()
      from io import BytesIO
      with Image.open(BytesIO(r.content)) as im: im.convert('RGB').save(out)
      return
    raise RuntimeError('ComfyUI completed without an image output.')
  raise RuntimeError('ComfyUI timed out')

def totals(pid,c):
 jobs=[j for j in all_rows('jobs',c) if j['project']==pid]; return sum(j['cost'] for j in jobs if j['status'] in ('queued','running','done','failed') and j.get('billable',False))
def find_scene(p,sid):
 for s in p['scenes']:
  if s['id']==sid: return s
 raise HTTPException(404,'Scene not found')
def queue(c,p,s,engine):
 capabilities=caps(); cost=0
 if engine=='local' and not capabilities['local']: raise HTTPException(409,'FFmpeg is required')
 if engine=='runway':
  if not capabilities['runway']: raise HTTPException(409,'Configure Runway key and rate on server')
  if p['aspect']=='1:1' or not 2<=s['duration']<=10 or not s['prompt'].strip() or len(s['prompt'])>1000: raise HTTPException(400,'Runway requires portrait/landscape, 2–10 seconds and prompt of 1–1000 characters')
  if s['image']: raise HTTPException(400,'Runway adapter is text-only; remove scene reference or select local motion')
  cost=int((rate()*s['duration']).to_integral_value(rounding=ROUND_CEILING))
 if engine=='comfy' and not capabilities['comfy']: raise HTTPException(409,'Configure a ComfyUI API workflow first')
 if engine=='comfy_video':
  if not capabilities['comfy_video'] or not capabilities['local']: raise HTTPException(409,'Configure a local video workflow and FFmpeg first')
  if s['image'] and not os.getenv('COMFY_VIDEO_IMAGE_NODE'): raise HTTPException(400,'Configure a video reference image node or remove the reference')
  if not s['prompt'].strip(): raise HTTPException(400,'Video prompt is required')
 if engine not in ('local','runway','comfy','comfy_video','export'): raise HTTPException(400,'Invalid engine')
 if totals(p['id'],c)+cost>p['budget']: raise HTTPException(409,'Project spending cap would be exceeded')
 if any(j['project']==p['id'] and j.get('scene')==(s['id'] if s else None) and j['status'] in ('queued','running') for j in all_rows('jobs',c)): raise HTTPException(409,'A job is already active for this target')
 j=dict(id=uid(),project=p['id'],scene=s['id'] if s else None,engine=engine,status='queued',cost=cost,billable=engine=='runway',snapshot=copy.deepcopy(s if s else p['scenes']),aspect=p['aspect'],created=time.time(),output=None,error=None);
 if engine=='export':
  j['audio_mix']=copy.deepcopy(p.get('audio_mix')); j['timeline_settings']=copy.deepcopy(p.get('timeline_settings'))
 put('jobs',j,c); return j

def export_job(j,out):
 if j.get('timeline_settings') or any(s.get('timeline_edit') and s['timeline_edit'].get('clip')==s.get('clip') for s in j['snapshot']):
  return timeline.render(j,out,globals())
 clips=[path(s['clip']) for s in j['snapshot']]; listing=MEDIA/(uid()+'.txt')
 listing.write_text(''.join("file '"+str(p).replace("'","'\\''")+"'\n" for p in clips))
 raw=MEDIA/(uid()+'.mp4'); mix=j.get('audio_mix')
 try:
  if mix and mix.get('file'):
   ff('-f','concat','-safe','0','-i',listing,'-c','copy',raw)
   length=sum(s['duration'] for s in j['snapshot']);vol=mix['volume']/100
   ff('-i',raw,'-stream_loop','-1','-i',path(mix['file']),'-filter_complex',f'[0:a]volume={mix["dialogue"]/100}[a];[1:a]volume={vol},afade=t=in:st=0:d=0.4,afade=t=out:st={max(0,length-0.5)}:d=0.5[b];[a][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[m]', '-map','0:v','-map','[m]','-c:v','copy','-c:a','aac','-ar','48000','-ac','2','-t',length,'-movflags','+faststart',out)
  else: ff('-f','concat','-safe','0','-i',listing,'-c','copy','-movflags','+faststart',out)
 finally: listing.unlink(missing_ok=True);raw.unlink(missing_ok=True)
 def stamp(sec):
  ms=int(sec*1000); return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'
 t=0; lines=[]
 for i,s in enumerate(j['snapshot'],1):
  if s['narration'].strip(): lines.append(f'{i}\n{stamp(t)} --> {stamp(t+s["duration"])}\n{s["narration"]}\n')
  t+=s['duration']
 out.with_suffix('.srt').write_text('\n'.join(lines),encoding='utf-8')

def worker():
 while not STOP.is_set():
  with LOCK,db() as c:
   j=next((x for x in reversed(all_rows('jobs',c)) if x['status']=='queued'),None)
   if j: j['status']='running'; put('jobs',j,c)
  if not j: STOP.wait(.4); continue
  out=MEDIA/(uid()+('.png' if j['engine']=='comfy' else '.mp4'))
  try:
   if j['engine']=='local': local_clip(j['snapshot'],j['aspect'],out)
   elif j['engine']=='runway': remote_runway(j['snapshot'],j['aspect'],out)
   elif j['engine']=='comfy': comfy_image(j['snapshot'],j['aspect'],out)
   elif j['engine']=='comfy_video':
    raw=MEDIA/(uid()+'.mp4');v=None
    try:
     snap=j['snapshot'];video_adapter.generate(snap,raw,path(snap['image']) if snap['image'] else None);v=voice_for(snap);normalize(raw,out,j['aspect'],snap['duration'],v)
    finally:
     raw.unlink(missing_ok=True)
     if v: v.unlink(missing_ok=True)
   else: export_job(j,out)
   with LOCK,db() as c:
    p=get('projects',j['project'],c); j.update(status='done',output=out.name)
    if j['engine']=='export':
     if p['scenes']==j['snapshot'] and p.get('audio_mix')==j.get('audio_mix') and p.get('timeline_settings')==j.get('timeline_settings'): p['export']=out.name
     else: j['error']='Export belongs to an earlier revision.'
    else:
     s=next((x for x in p['scenes'] if x['id']==j['scene']),None)
     if s and s['revision']==j['snapshot']['revision']:
      if j['engine']=='comfy': s.update(image=out.name,clip=None,revision=s['revision']+1)
      else: s['clip']=out.name
      s['approved']=False; p['export']=None
     else: j['error']='Output belongs to an earlier scene revision.'
    put('projects',p,c); put('jobs',j,c)
  except Exception as e:
   out.unlink(missing_ok=True); out.with_suffix('.srt').unlink(missing_ok=True)
   # Do not expose provider URLs, credentials or raw response bodies.
   err=f'Provider HTTP {e.response.status_code}; inspect provider dashboard.' if isinstance(e,httpx.HTTPStatusError) else ('Provider/network failure; inspect provider dashboard.' if isinstance(e,httpx.HTTPError) else str(e)[:800])
   with LOCK,db() as c: j.update(status='failed',error=err); put('jobs',j,c)

@asynccontextmanager
async def life(app):
 global WORKER
 # Never clear a stop signal while an earlier worker can still write to this database.
 if WORKER is not None and WORKER.is_alive():
  raise RuntimeError('Previous rendering worker is still shutting down.')
 init(); STOP.clear()
 WORKER=threading.Thread(target=worker,daemon=True); WORKER.start()
 try:
  yield
 finally:
  STOP.set(); WORKER.join(timeout=1)
app=FastAPI(title='SnowGen Studio',version='0.6.0',lifespan=life)
@app.middleware('http')
async def local_guard(req:Request,call_next):
 # Local-only application: reject DNS rebinding and cross-site reads as well as writes.
 host=req.headers.get('host','').lower()
 if not re.fullmatch(r'(localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?',host):
  return JSONResponse({'detail':'Local host required'},403)
 origin=req.headers.get('origin')
 if req.headers.get('sec-fetch-site')=='cross-site' or (origin and origin not in (f'http://{host}',f'https://{host}')):
  return JSONResponse({'detail':'Cross-origin request blocked'},403)
 response=await call_next(req)
 response.headers['X-Content-Type-Options']='nosniff'
 response.headers['X-Frame-Options']='DENY'
 response.headers['Referrer-Policy']='no-referrer'
 if req.url.path.startswith(('/api/','/media/')): response.headers['Cache-Control']='no-store'
 return response
class NewProject(BaseModel):
 title:str=Field(min_length=1,max_length=100); aspect:str='9:16'; budget:int=Field(default=0,ge=0,le=10000000); template:str='blank'
class SceneEdit(BaseModel):
 title:str=Field(min_length=1,max_length=120); prompt:str=Field(max_length=4000); narration:str=Field(max_length=1000); duration:int=Field(ge=2,le=20); image:str|None=None; voice:bool=False
class Character(BaseModel):
 name:str=Field(min_length=1,max_length=100); description:str=Field(max_length=3000); image:str|None=None
class Budget(BaseModel): budget:int=Field(ge=0,le=10000000)
class Generate(BaseModel):
 engine:str='local'
 confirm_paid:bool=False
class Approval(BaseModel): approved:bool
class Move(BaseModel): delta:int=Field(ge=-1,le=1)
@app.get('/api/state')
def state():
 with LOCK,db() as c:
  ps=all_rows('projects',c); js=all_rows('jobs',c)
  for p in ps: p['committed']=totals(p['id'],c)
  return {'projects':ps,'jobs':[{k:v for k,v in j.items() if k!='snapshot'} for j in js],'providers':caps()}
@app.post('/api/projects')
def new(p:NewProject):
 if p.aspect not in ('9:16','16:9','1:1'): raise HTTPException(400,'Unsupported aspect')
 obj=project(p.title,p.aspect,p.budget,p.template)
 with LOCK,db() as c: put('projects',obj,c)
 return obj
@app.patch('/api/projects/{pid}/budget')
def budget(pid:str,b:Budget):
 with LOCK,db() as c:
  p=get('projects',pid,c)
  if b.budget<totals(pid,c): raise HTTPException(409,'Budget is below committed cost')
  p['budget']=b.budget; put('projects',p,c); return p
@app.post('/api/projects/{pid}/scenes')
def add(pid:str):
 with LOCK,db() as c:
  p=get('projects',pid,c); s=scene(); p['scenes'].append(s); p['export']=None; put('projects',p,c); return s
@app.put('/api/projects/{pid}/scenes/{sid}')
def edit(pid:str,sid:str,e:SceneEdit):
 if e.image:
  if not e.image.endswith('.png'): raise HTTPException(400,'Expected an image')
  path(e.image)
 with LOCK,db() as c:
  p=get('projects',pid,c); s=find_scene(p,sid); fields=e.model_dump()
  if any(s.get(k)!=v for k,v in fields.items()): s.update(**fields,revision=s['revision']+1,clip=None,approved=False); p['export']=None; put('projects',p,c)
  return s
@app.delete('/api/projects/{pid}/scenes/{sid}')
def delete(pid:str,sid:str):
 with LOCK,db() as c:
  p=get('projects',pid,c); s=find_scene(p,sid); p['scenes'].remove(s); p['export']=None; put('projects',p,c); return {'ok':True}
@app.post('/api/projects/{pid}/scenes/{sid}/move')
def move(pid:str,sid:str,m:Move):
 with LOCK,db() as c:
  p=get('projects',pid,c); s=find_scene(p,sid); i=p['scenes'].index(s); n=i+m.delta
  if 0<=n<len(p['scenes']): p['scenes'][i],p['scenes'][n]=p['scenes'][n],p['scenes'][i]; p['export']=None; put('projects',p,c)
  return p
@app.post('/api/projects/{pid}/scenes/{sid}/generate')
def generate(pid:str,sid:str,g:Generate):
 if g.engine=='export': raise HTTPException(400,'Invalid scene engine')
 if g.engine=='runway' and not g.confirm_paid: raise HTTPException(409,'Explicit paid generation confirmation required')
 with LOCK,db() as c:
  p=get('projects',pid,c); s=find_scene(p,sid); return queue(c,p,s,g.engine)
@app.post('/api/projects/{pid}/scenes/{sid}/approve')
def approve(pid:str,sid:str,a:Approval):
 with LOCK,db() as c:
  p=get('projects',pid,c); s=find_scene(p,sid)
  if a.approved and any(j['project']==pid and j['scene']==sid and j['status'] in ('queued','running') for j in all_rows('jobs',c)): raise HTTPException(409,'Wait for active generation before approval')
  if a.approved and not s['clip']: raise HTTPException(409,'Generate a clip before approval')
  s['approved']=a.approved; p['export']=None; put('projects',p,c); return s
@app.post('/api/projects/{pid}/export')
def export(pid:str):
 with LOCK,db() as c:
  p=get('projects',pid,c)
  if not p['scenes'] or any(not s['approved'] or not s['clip'] for s in p['scenes']): raise HTTPException(409,'Approve every scene before export')
  return queue(c,p,None,'export')
@app.post('/api/projects/{pid}/characters')
def character(pid:str,x:Character):
 if x.image:
  if not x.image.endswith('.png'): raise HTTPException(400,'Expected an image')
  path(x.image)
 with LOCK,db() as c:
  p=get('projects',pid,c); ch=dict(id=uid(),**x.model_dump()); p['characters'].append(ch); put('projects',p,c); return ch
@app.delete('/api/projects/{pid}/characters/{cid}')
def remove_character(pid:str,cid:str):
 with LOCK,db() as c:
  p=get('projects',pid,c); p['characters']=[x for x in p['characters'] if x['id']!=cid]; put('projects',p,c); return {'ok':True}
@app.post('/api/jobs/{jid}/cancel')
def cancel(jid:str):
 with LOCK,db() as c:
  j=get('jobs',jid,c)
  if j['status']!='queued': raise HTTPException(409,'Only queued jobs can be canceled')
  j['status']='canceled'; put('jobs',j,c); return j
@app.post('/api/upload')
async def upload(file:UploadFile=File(...)):
 from io import BytesIO
 b=await file.read(15_000_001)
 if len(b)>15_000_000: raise HTTPException(413,'15 MB limit')
 try:
  with Image.open(BytesIO(b)) as im:
   if im.width*im.height>30_000_000: raise ValueError('Image too large')
   im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((2048,2048)); name=uid()+'.png'; im.save(MEDIA/name)
 except Exception: raise HTTPException(400,'Upload a valid image up to 30 megapixels')
 return {'name':name}
@app.get('/media/{name}')
def media(name:str): return FileResponse(path(name))
from studio_plus import register
register(app, globals())
timeline.register(app, globals())
from control import register as register_control
register_control(app, globals())
from mission import register as register_mission
register_mission(app, globals())
from creative_dna import register as register_dna
register_dna(app, globals())
from creative_suite import register as register_suite
register_suite(app, globals())
from clipper import register as register_clipper
register_clipper(app)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.get('/')
def home(): return FileResponse(ROOT/'static/index.html')
