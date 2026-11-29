import os, tempfile, time, subprocess, json, io
os.environ['SNOWGEN_DATA']=tempfile.mkdtemp(prefix='snowgen-test-')
from fastapi.testclient import TestClient
from PIL import Image
import app

def wait(c,jid):
 for _ in range(160):
  j=next(j for j in c.get('/api/state').json()['jobs'] if j['id']==jid)
  if j['status'] not in ('queued','running'): return j
  time.sleep(.25)
 raise AssertionError('Job timeout')

def test_full_production(monkeypatch):
 monkeypatch.delenv('RUNWAY_API_KEY',raising=False)
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'QA production','aspect':'16:9','budget':0}).json(); base='/api/projects/'+p['id']; s=p['scenes'][0]; sc=base+'/scenes/'+s['id']
  assert c.post(base+'/export').status_code==409
  assert c.post(sc+'/approve',json={'approved':True}).status_code==409
  assert c.post(sc+'/generate',json={'engine':'runway'}).status_code==409
  buf=io.BytesIO(); Image.new('RGB',(640,360),'#225577').save(buf,'PNG')
  img=c.post('/api/upload',files={'file':('photo.png',buf.getvalue(),'image/png')}).json()['name']
  assert c.post('/api/upload',files={'file':('bad.png',b'not an image','image/png')}).status_code==400
  assert c.post(base+'/characters',json={'name':'Hero','description':'Blue','image':img}).status_code==200
  payload={'title':'Hook','prompt':'Original story','narration':'Hello world','duration':2,'image':img,'voice':app.caps()['voice']}
  assert c.put(sc,json=payload).status_code==200
  j=wait(c,c.post(sc+'/generate',json={'engine':'local'}).json()['id']); assert j['status']=='done',j
  assert c.get('/media/'+j['output']).status_code==200
  assert c.post(sc+'/approve',json={'approved':True}).status_code==200
  payload['title']='Revised hook'; assert not c.put(sc,json=payload).json()['approved']
  j=wait(c,c.post(sc+'/generate',json={'engine':'local'}).json()['id']); assert j['status']=='done',j
  c.post(sc+'/approve',json={'approved':True})
  s2=c.post(base+'/scenes').json(); sc2=base+'/scenes/'+s2['id']; c.put(sc2,json={'title':'End','prompt':'Thank you','narration':'End','duration':2})
  j=wait(c,c.post(sc2+'/generate',json={'engine':'local'}).json()['id']); assert j['status']=='done',j
  c.post(sc2+'/approve',json={'approved':True}); c.post(sc2+'/move',json={'delta':-1})
  j=wait(c,c.post(base+'/export').json()['id']); assert j['status']=='done',j
  out=app.MEDIA/j['output']; meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(out)])); assert 3.9<float(meta['format']['duration'])<4.2; assert {s['codec_type'] for s in meta['streams']}=={'video','audio'}
  assert 'End' in out.with_suffix('.srt').read_text()
  assert c.get('/api/state').json()['projects'][0]['export']==out.name
  assert c.get('/media/../../app.py').status_code==404
  assert c.post('/api/projects',json={'title':'x'},headers={'Origin':'https://evil.example'}).status_code==403
  monkeypatch.setenv('RUNWAY_API_KEY','fake'); monkeypatch.setenv('RUNWAY_CENTS_PER_SECOND','12.5')
  assert c.post(sc2+'/generate',json={'engine':'runway'}).status_code==409

def test_restart_persistence():
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Persist me','template':'story'}).json(); assert len(p['scenes'])==3
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  assert any(x['id']==p['id'] for x in c.get('/api/state').json()['projects'])

def test_director_factory_and_soundtrack(monkeypatch):
 import wave, struct, math
 monkeypatch.delenv('RUNWAY_API_KEY',raising=False)
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Director test','aspect':'1:1'}).json();base='/api/projects/'+p['id']
  brief={'idea':'A dog finds a hidden garden','runtime':7,'count':3,'format':'story','narration':True}
  assert c.post(base+'/director',json={'brief':dict(brief,runtime=6,count=6),'mode':'replace'}).status_code==400
  r=c.post(base+'/director',json={'brief':brief,'mode':'replace'});assert r.status_code==200,r.text;p=r.json();assert [s['duration'] for s in p['scenes']]==[3,2,2]
  assert c.get(base+'/inspector').json()['ready'] is False
  ch=c.post(base+'/characters',json={'name':'Twig','description':'A small brown dog'}).json();sid=p['scenes'][0]['id'];sc=base+'/scenes/'+sid
  for _ in range(2):
   r=c.post(sc+'/cast',json={'ids':[ch['id']]});assert r.status_code==200,r.text
  assert r.json()['prompt'].count('CAST CONTINUITY:')==1
  assert c.put(base+'/characters/'+ch['id'],json={'name':'Twig','description':'A small brown dog with a red scarf'}).status_code==200
  assert c.post(sc+'/cast',json={'ids':[ch['id']]}).status_code==200
  monkeypatch.setenv('RUNWAY_API_KEY','fake');monkeypatch.setenv('RUNWAY_CENTS_PER_SECOND','10')
  assert c.post(base+'/batch',json={'engine':'runway'}).status_code==400
  assert c.post(base+'/batch',json={'engine':'runway','confirm_paid':True}).status_code==400
  assert not [j for j in c.get('/api/state').json()['jobs'] if j['project']==p['id']]
  b=c.post(base+'/batch',json={'engine':'local'});assert b.status_code==200,b.text;assert b.json()['queued']==3
  assert c.post(base+'/batch',json={'engine':'local'}).json()['queued']==0
  for jid in b.json()['jobs']: assert wait(c,jid)['status']=='done'
  takes=c.get(sc+'/takes').json();assert len(takes)==1
  assert c.post(sc+'/restore',json={'job':takes[0]['id']}).json()['clip']==takes[0]['output']
  for s in p['scenes']: assert c.post(base+'/scenes/'+s['id']+'/approve',json={'approved':True}).status_code==200
  assert c.get(base+'/inspector').json()['ready'] is True
  buf=io.BytesIO()
  with wave.open(buf,'wb') as w:
   w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(b''.join(struct.pack('<h',int(5000*math.sin(2*math.pi*440*i/16000))) for i in range(16000)))
  r=c.post('/api/audio',files={'file':('tone.wav',buf.getvalue(),'audio/wav')});assert r.status_code==200,r.text
  assert c.put(base+'/mix',json={'file':r.json()['name'],'volume':25,'dialogue':80}).status_code==200
  j=wait(c,c.post(base+'/export').json()['id']);assert j['status']=='done',j
  meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(app.MEDIA/j['output'])]));assert 6.9<float(meta['format']['duration'])<7.2
  assert c.get(base+'/manifest').json()['schema']=='snowgen-production-v2'
  dup=c.post(base+'/duplicate',json={'title':'New episode'}).json();assert dup['budget']==0 and dup['id']!=p['id'] and all(not s['clip'] and not s['approved'] for s in dup['scenes']);assert dup['scenes'][0]['cast']==[dup['characters'][0]['id']]

def test_atomic_batch(monkeypatch):
 monkeypatch.setenv('RUNWAY_API_KEY','fake');monkeypatch.setenv('RUNWAY_CENTS_PER_SECOND','10')
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Budget transaction','aspect':'9:16','budget':50,'template':'story'}).json();base='/api/projects/'+p['id']
  r=c.post(base+'/batch',json={'engine':'runway','confirm_paid':True});assert r.status_code==409,r.text
  assert not [j for j in c.get('/api/state').json()['jobs'] if j['project']==p['id']]

def test_local_video_adapter_mock(monkeypatch,tmp_path):
 import video_adapter
 from unittest.mock import MagicMock
 workflow=tmp_path/'workflow.json';workflow.write_text(json.dumps({'6':{'inputs':{'text':'old'}},'9':{'inputs':{}}}))
 for key,value in {'COMFY_VIDEO_WORKFLOW':str(workflow),'COMFY_VIDEO_PROMPT_NODE':'6','COMFY_VIDEO_OUTPUT_NODE':'9'}.items():monkeypatch.setenv(key,value)
 assert video_adapter.configured()
 client=MagicMock();client.__enter__.return_value=client
 client.post.return_value.json.return_value={'prompt_id':'abc'}
 client.get.return_value.json.return_value={'abc':{'outputs':{'9':{'videos':[{'filename':'result.mp4','type':'output'}]}}}}
 stream=client.stream.return_value.__enter__.return_value;stream.iter_bytes.return_value=[b'fake video bytes']
 monkeypatch.setattr(video_adapter.httpx,'Client',lambda **kw:client)
 raw=tmp_path/'video.mp4';video_adapter.generate({'prompt':'New scene'},raw);assert raw.read_bytes()==b'fake video bytes'
 assert client.post.call_args.kwargs['json']['prompt']['6']['inputs']['text']=='New scene'

def test_ollama_structured_plan(monkeypatch):
 import director
 from unittest.mock import MagicMock
 monkeypatch.setenv('OLLAMA_MODEL','test-local')
 client=MagicMock();client.__enter__.return_value=client
 client.post.return_value.json.return_value={'message':{'content':json.dumps({'shots':[{'title':str(i),'prompt':'A dog explores a garden','narration':'Test','duration':2} for i in range(3)]})}}
 monkeypatch.setattr(director.httpx,'Client',lambda **kw:client)
 b=director.Brief(idea='A curious dog',runtime=10,count=3,engine='ollama',narration=False)
 result=director.make_plan(b,[]);assert [s.duration for s in result]==[4,3,3] and all(not s.narration for s in result)
 assert client.post.call_args.kwargs['json']['stream'] is False

def test_timeline_import_trim_dissolve_captions_and_qa(tmp_path):
 import timeline
 source=tmp_path/'source.mp4'
 app.ff('-f','lavfi','-i','testsrc2=size=320x240:rate=24','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',source)
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Timeline test','aspect':'1:1'}).json();base='/api/projects/'+p['id'];ids=[p['scenes'][0]['id'],c.post(base+'/scenes').json()['id']]
  for i,sid in enumerate(ids):
   sc=base+'/scenes/'+sid
   assert c.put(sc,json={'title':f'Clip {i}','prompt':'Test','narration':f'Caption {i}','duration':3}).status_code==200
   with source.open('rb') as f:r=c.post(sc+'/import-video',files={'file':('source.mp4',f,'video/mp4')})
   assert r.status_code==200,r.text
   assert c.post(sc+'/approve',json={'approved':True}).status_code==200
   r=c.put(sc+'/timeline',json={'start':.5,'end':2.5,'transition':'dissolve' if i else 'cut','overlap':.5,'zoom':1.05,'gain':60});assert r.status_code==200,r.text;assert r.json()['approved']
  assert c.put(base+'/timeline/order',json={'ids':[ids[0],ids[0]]}).status_code==409
  assert c.put(base+'/timeline/order',json={'ids':ids[::-1]}).status_code==200
  assert c.put(base+'/timeline/order',json={'ids':ids}).status_code==200
  assert c.put(base+'/scenes/'+ids[0]+'/timeline',json={'start':0,'end':4}).status_code==400
  qa=c.get(base+'/scenes/'+ids[0]+'/qa');assert qa.status_code==200,qa.text;assert qa.json()['audio_stream'] and qa.json()['sampled_frames']>=5
  t=c.get(base+'/timeline').json();assert t['duration']==3.5 and t['clips'][1]['start']==1.5
  assert c.put(base+'/timeline/settings',json={'captions':'bold'}).status_code==200
  j=wait(c,c.post(base+'/export').json()['id']);assert j['status']=='done',j
  out=app.MEDIA/j['output'];m=timeline.probe(out);assert 3.4<float(m['format']['duration'])<3.7,m['format'];sub=out.with_suffix('.srt').read_text();assert '00:00:01,750' in sub and '00:00:03,500' in sub
  assert c.get('/api/state').json()['projects'][0]['export']==out.name
  # Exercise dip-through-black, a subsequent hard cut, and project soundtrack together.
  sid3=c.post(base+'/scenes').json()['id'];sc3=base+'/scenes/'+sid3
  with source.open('rb') as f:r=c.post(sc3+'/import-video',files={'file':('source.mp4',f,'video/mp4')})
  assert r.status_code==200,r.text
  assert c.post(sc3+'/approve',json={'approved':True}).status_code==200
  assert c.put(base+'/scenes/'+ids[1]+'/timeline',json={'start':.5,'end':2.5,'transition':'fade','overlap':.5}).status_code==200
  soundtrack=tmp_path/'music.wav';app.ff('-f','lavfi','-i','sine=frequency=330:sample_rate=48000','-t','2',soundtrack)
  with soundtrack.open('rb') as f:r=c.post('/api/audio',files={'file':('music.wav',f,'audio/wav')})
  assert r.status_code==200,r.text
  assert c.put(base+'/mix',json={'file':r.json()['name'],'volume':20,'dialogue':80}).status_code==200
  j2=wait(c,c.post(base+'/export').json()['id']);assert j2['status']=='done',j2
  assert 6.4<float(timeline.probe(app.MEDIA/j2['output'])['format']['duration'])<6.7
  if os.getenv('SNOWGEN_DEMO_OUT'):
   import shutil;shutil.copyfile(out,os.environ['SNOWGEN_DEMO_OUT'])
  with source.open('rb') as f:r=c.post(base+'/scenes/'+ids[0]+'/import-video',files={'file':('source.mp4',f,'video/mp4')})
  assert r.status_code==200 and not r.json()['approved'] and 'timeline_edit' not in r.json()

def test_timeline_math_and_stale_take():
 import timeline
 s=[dict(id='a',title='A',narration='A',duration=3,clip='new',timeline_edit={'clip':'old','start':1,'end':2}),dict(id='b',title='B',narration='B',duration=3,clip='clip',timeline_edit={'clip':'clip','start':0,'end':1,'transition':'fade','overlap':2})]
 t=timeline.plan(s);assert t['duration']==3.5 and t['clips'][0]['duration']==3 and t['clips'][1]['overlap']==.5
 assert list(timeline.cues(t['clips']))[0][:2]==(0,2.75)

def test_router_policy_and_stale_plan(monkeypatch):
 monkeypatch.setenv('RUNWAY_API_KEY','fake');monkeypatch.setenv('RUNWAY_CENTS_PER_SECOND','10')
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Router test','template':'story','budget':55}).json();base='/api/projects/'+p['id']+'/route'
  policy={'mode':'cinema','allow_paid':True,'allow_draft':True}
  r=c.post(base+'/preview',json=policy).json();assert r['cost']==50 and [x['engine'] for x in r['scenes']]==['runway','local','local'];assert not r['blocked']
  assert c.post(base+'/queue',json={**policy,'token':'bad'}).status_code==409
  r=c.post(base+'/preview',json={'mode':'draft'}).json();assert r['cost']==0 and len(r['scenes'])==3
  out=c.post(base+'/queue',json={'mode':'draft','token':r['token']});assert out.status_code==200,out.text
  for jid in out.json()['jobs']:assert wait(c,jid)['status']=='done'
  assert c.post(base+'/queue',json={'mode':'draft','token':r['token']}).status_code==409
  assert c.get('/api/diagnostics').json()['tools']['ffmpeg']

def test_portable_roundtrip_and_traversal():
 import zipfile
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Portable','budget':123}).json();base='/api/projects/'+p['id'];s=p['scenes'][0];sc=base+'/scenes/'+s['id']
  b=io.BytesIO();Image.new('RGB',(120,80),'blue').save(b,'PNG');im=c.post('/api/upload',files={'file':('ref.png',b.getvalue())}).json()['name']
  c.put(sc,json={'title':'A clip','prompt':'blue sky','narration':'hi','duration':2,'image':im});j=wait(c,c.post(sc+'/generate',json={'engine':'local'}).json()['id']);assert j['status']=='done';c.post(sc+'/approve',json={'approved':True})
  pkg=c.get(base+'/package');assert pkg.status_code==200
  new=c.post('/api/packages/import',files={'file':('project.zip',pkg.content,'application/zip')});assert new.status_code==200,new.text
  q=new.json();assert q['id']!=p['id'] and q['budget']==0 and not q['scenes'][0]['approved'] and q['scenes'][0]['clip']!=j['output'];assert c.get('/media/'+q['scenes'][0]['clip']).status_code==200
  bad=io.BytesIO()
  with zipfile.ZipFile(bad,'w') as z:z.writestr('project.json','{}');z.writestr('../evil','x')
  assert c.post('/api/packages/import',files={'file':('bad.zip',bad.getvalue())}).status_code==400


def test_mission_control_end_to_end():
 import hashlib
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  p=c.post('/api/projects',json={'title':'Mission control','aspect':'16:9','budget':0}).json()
  base='/api/projects/'+p['id']; sc=base+'/scenes/'+p['scenes'][0]['id']
  policy={'engine':'local','max_attempts':1}
  preview=c.post(base+'/mission/preview',json=policy).json()
  assert preview['counts']['repairable']==1
  assert c.post(base+'/mission/advance',json={**policy,'token':'stale'}).status_code==409
  r=c.put(sc,json={'title':'Mission hook','prompt':'A blue sky','narration':'Hello','duration':2})
  assert r.status_code==200,r.text
  assert c.post(base+'/mission/advance',json={**policy,'token':preview['token']}).status_code==409
  preview=c.post(base+'/mission/preview',json=policy).json()
  r=c.post(base+'/mission/advance',json={**policy,'token':preview['token']})
  assert r.status_code==200,r.text
  j=wait(c,r.json()['jobs'][0]);assert j['status']=='done',j
  assert j['mission_repair'] and j['cost']==0
  preview=c.post(base+'/mission/preview',json=policy).json()
  assert preview['counts']['human_review']==1 and not preview['ready_to_export']
  assert c.post(base+'/mission/advance',json={**policy,'token':preview['token']}).json()['jobs']==[]
  assert c.post(sc+'/approve',json={'approved':True}).status_code==200
  preview=c.post(base+'/mission/preview',json=policy).json()
  assert preview['ready_to_export']
  r=c.post(base+'/mission/advance',json={**policy,'token':preview['token']})
  assert r.status_code==200,r.text
  export=wait(c,r.json()['jobs'][0]);assert export['status']=='done',export
  receipt=c.get(base+'/mission/provenance').json()
  assert receipt['scene_records'][0]['source']=='local'
  assert receipt['scene_records'][0]['sha256']==hashlib.sha256((app.MEDIA/j['output']).read_bytes()).hexdigest()
  assert receipt['export']['sha256']==hashlib.sha256((app.MEDIA/export['output']).read_bytes()).hexdigest()
  assert len(receipt['manifest_sha256'])==64


def test_mission_retry_limit_and_protection():
 from mission import mission_plan, MissionPolicy
 p={'id':'project','aspect':'16:9','scenes':[{'id':'a','title':'A','revision':2,'duration':3,'clip':None,'approved':False,'prompt':'x','image':None}]}
 job={'project':'project','scene':'a','snapshot':{'revision':2},'status':'failed','engine':'local','mission_repair':True}
 policy=MissionPolicy(max_attempts=1)
 caps={'local':True}
 assert mission_plan(p,[job],policy,caps,None)['counts']['retry_limit']==1
 job['status']='canceled'
 assert mission_plan(p,[job],policy,caps,None)['counts']['repairable']==1
 job['status']='failed'
 p['scenes'][0]['approved']=True
 assert mission_plan(p,[job],policy,caps,None)['counts']['review_required']==1
 p['scenes'][0]['approved']=False;p['scenes'][0]['revision']=3
 assert mission_plan(p,[job],policy,caps,None)['counts']['repairable']==1
 job['status']='running'
 assert mission_plan(p,[job],policy,caps,None)['counts']['rendering']==1


def test_creative_dna_and_local_security():
 with TestClient(app.app,base_url='http://127.0.0.1') as c:
  assert c.get('/api/state',headers={'Host':'attacker.example'}).status_code==403
  assert c.get('/api/state',headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
  assert c.get('/api/state',headers={'Origin':'https://attacker.example'}).status_code==403
  assert c.get('/api/state').headers['cache-control']=='no-store'
  p=c.post('/api/projects',json={'title':'Creative rules','template':'story'}).json()
  base='/api/projects/'+p['id']; sid=p['scenes'][0]['id']
  sc=base+'/scenes/'+sid
  assert c.post(sc+'/generate',json={'engine':'runway'}).status_code==409
  char=p['characters'][0]['id']
  assert c.post(sc+'/cast',json={'ids':[char]}).status_code==200
  r=c.put(base+'/dna',json={'world':'Blue garden','visual_style':'Crayon'});assert r.status_code==200,r.text
  old=r.json()['token']
  r=c.put(base+'/dna',json={'world':'Green garden','visual_style':'Crayon'});assert r.status_code==200,r.text
  assert c.post(base+'/dna/apply',json={'token':old}).status_code==409
  r=c.post(base+'/dna/apply',json={'token':r.json()['token']});assert r.status_code==200,r.text
  assert r.json()['applied']==3
  assert c.post(base+'/dna/apply',json={'token':r.json()['report']['token']}).json()['applied']==0
  state=next(x for x in c.get('/api/state').json()['projects'] if x['id']==p['id'])
  prompt=state['scenes'][0]['prompt']
  assert prompt.count('CREATIVE DNA:')==1 and prompt.count('CAST CONTINUITY:')==1
  assert 'Green garden' in prompt and 'Blue garden' not in prompt
  assert prompt.endswith(state['scenes'][0]['cast_suffix'])
  package=c.get(base+'/package');assert package.status_code==200
  imported=c.post('/api/packages/import',files={'file':('project.zip',package.content,'application/zip')})
  assert imported.status_code==200,imported.text
  assert imported.json()['creative_dna']['world']=='Green garden'


def test_dna_protected_and_active():
 from creative_dna import plan
 p={'id':'p','creative_dna':{'world':'Garden'},'scenes':[
 {'id':'a','title':'Approved','prompt':'old','approved':True,'clip':'x'},
 {'id':'b','title':'Rendering','prompt':'old','approved':False,'clip':None},
 {'id':'c','title':'Eligible','prompt':'old','approved':False,'clip':'y'}]}
 jobs=[{'project':'p','scene':'b','status':'running'}]
 result=plan(p,jobs)
 assert [x['status'] for x in result['scenes']]==['protected','active','apply']
 assert result['scenes'][2]['invalidates_clip']


def test_interrupted_job_recovery_is_idempotent(monkeypatch,tmp_path):
 monkeypatch.setattr(app,'DB',tmp_path/'recovery.db')
 app.init()
 p=app.project('Recovery drill','16:9',1000,'blank')
 s=p['scenes'][0]
 def job(engine,status,cost=0):
  return dict(id=app.uid(),project=p['id'],scene=s['id'],engine=engine,status=status,
              cost=cost,billable=engine=='runway',snapshot=s.copy(),output=None,error=None)
 paid=job('runway','running',125)
 local=job('local','running')
 queued=job('local','queued')
 done=job('runway','done',75)
 with app.db() as c:
  app.put('projects',p,c)
  for j in (paid,local,queued,done): app.put('jobs',j,c)
 app.init()
 with app.db() as c:
  recovered={j['id']:j for j in app.all_rows('jobs',c)}
  assert recovered[paid['id']]['recovery']=='billing_uncertain'
  assert recovered[local['id']]['recovery']=='interrupted'
  assert recovered[paid['id']]['status']==recovered[local['id']]['status']=='failed'
  assert recovered[queued['id']]==queued and recovered[done['id']]==done
  assert app.totals(p['id'],c)==200
  assert app.get('projects',p['id'],c)==p
 app.init()
 with app.db() as c:
  assert {j['id']:j for j in app.all_rows('jobs',c)}==recovered


def test_restart_refuses_overlapping_worker(monkeypatch):
 import asyncio
 class BusyWorker:
  def is_alive(self): return True
 monkeypatch.setattr(app,'WORKER',BusyWorker())
 async def attempt():
  try:
   async with app.life(app.app):
    raise AssertionError('Overlapping worker was started')
  except RuntimeError as exc:
   assert 'still shutting down' in str(exc)
 asyncio.run(attempt())
