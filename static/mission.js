let missionReport=null;
function missionPolicy(){const f=$('#missionForm');return {engine:f.engine.value,max_attempts:Number(f.max_attempts.value)}}
function drawMission(){
 missionReport=null;
 $('#main').innerHTML='<div class="hero plushero"><div class="eyebrow">04 / PRODUCTION MISSION CONTROL</div><h1>Direct the whole production.</h1><p>Inspect technical footage, repair only missing or defective unapproved scenes, then assemble after creative approval. No paid-provider fallback.</p></div><div class="workspace"><div class="panel"><h2>Mission policy</h2><form id="missionForm"><label>Repair engine<select name="engine"><option value="local">Draft motion graphics (not generative AI)</option><option value="comfy_video">Configured ComfyUI generative video</option></select></label><label>Maximum repair attempts per scene revision<select name="max_attempts"><option>1</option><option selected>2</option><option>3</option></select></label><button class="primary">Inspect production</button></form><div id="missionResult" class="notice">Inspect before advancing. Approved footage is protected.</div></div><div class="panel"><h2>Production receipt</h2><p>Download SHA-256 hashes and generation source information for current clips and the final export. This is a local integrity record, not a signed authenticity certificate.</p><button data-mission="provenance">Download integrity manifest</button><div class="divider"></div><h2>Creative approval gate</h2><p>Mission Control will never approve a scene for you. Review creative quality in Studio. An export can be queued only after all footage passes technical checks and has human approval.</p><button data-tab="studio">Open Studio</button></div></div>';
}
function showMission(r){
 missionReport=r;
 const counts=Object.entries(r.counts).map(([k,v])=>'<div class="row spread"><span>'+esc(k.replaceAll('_',' '))+'</span><b>'+v+'</b></div>').join('');
 const scenes=r.scenes.map(s=>'<div class="engine"><b>'+esc(s.title)+'</b> '+pill(s.stage)+'<p>'+esc(s.issues.join(', ')||'No technical defect detected')+' · '+s.attempts+' repair attempts</p><p>'+esc(s.reason)+'</p></div>').join('');
 $('#missionResult').innerHTML=counts+'<div class="divider"></div>'+scenes+'<button data-mission="advance" '+(r.exporting||(!r.ready_to_export&&!r.counts.repairable)?'disabled':'')+'>'+ (r.ready_to_export?'Queue final export':'Queue bounded repairs')+'</button><p>Estimated direct provider charges: $0. Configured infrastructure may have costs.</p>';
}
document.addEventListener('change',e=>{if(e.target.closest('#missionForm')){missionReport=null;$('#missionResult').textContent='Policy changed. Inspect again.'}});
document.addEventListener('submit',async e=>{
 if(e.target.id!=='missionForm')return;e.preventDefault();if(busy)return;busy=true;
 const projectId=pid;
 try{const r=await api('/api/projects/'+projectId+'/mission/preview','POST',missionPolicy());if(pid===projectId&&tab==='mission')showMission(r)}catch(err){toast(err.message)}finally{busy=false}
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-mission]');if(!b||busy)return;busy=true;
 const projectId=pid;
 try{
  if(b.dataset.mission==='advance'&&missionReport){
   const r=await api('/api/projects/'+projectId+'/mission/advance','POST',{...missionPolicy(),token:missionReport.token});
   await refresh();toast(r.jobs.length+' jobs queued. Inspect again when complete.');
  }else if(b.dataset.mission==='provenance'){
   const r=await api('/api/projects/'+projectId+'/mission/provenance');
   const url=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}));
   const a=document.createElement('a');a.href=url;a.download='snowgen-provenance.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
 }catch(err){toast(err.message)}finally{busy=false}
});
