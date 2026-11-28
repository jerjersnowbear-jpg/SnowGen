let dnaReport=null;
function drawDNA(){
 dnaReport=null;
 const d=p().creative_dna||{};
 const fields=[['world','World and recurring locations'],['visual_style','Visual style and camera language'],['continuity','Continuity rules and recurring objects'],['restrictions','Creative restrictions']];
 $('#main').innerHTML='<div class="hero plushero"><div class="eyebrow">05 / CREATIVE INTELLIGENCE</div><h1>Give your production a creative DNA.</h1><p>Keep a reusable world, look and continuity guide. Preview how rules will affect scene prompts without changing approved footage.</p></div><div class="workspace"><div class="panel"><h2>Production bible</h2><form id="dnaForm">'+fields.map(([key,label])=>'<label>'+label+'<textarea name="'+key+'" maxlength="500" rows="4">'+esc(d[key]||'')+'</textarea></label>').join('')+'<button class="primary">Save rules and preview</button></form></div><div class="panel"><h2>Continuity impact</h2><p>Saving rules does not change existing footage. Applying rules may invalidate unapproved clips and trims. Approved footage is protected.</p><button data-dna="preview">Inspect saved rules</button><div id="dnaResult" class="notice">No scene changes have been applied.</div></div></div>';
}
function showDNA(r){
 dnaReport=r;
 $('#dnaResult').innerHTML=r.scenes.map(s=>'<div class="engine"><b>'+esc(s.title)+'</b> '+pill(s.status)+'<p>'+s.prompt_length+' characters'+(s.runway_length_warning?' · exceeds current Runway adapter prompt limit':'')+(s.invalidates_clip?' · replaces current unapproved clip':'')+'</p></div>').join('')+'<button data-dna="apply" '+(r.scenes.some(s=>s.status==='apply')?'':'disabled')+'>Apply to eligible scenes</button>';
}
document.addEventListener('input',e=>{if(e.target.closest('#dnaForm')){dnaReport=null;$('#dnaResult').textContent='Unsaved rules. Save before applying.'}});
document.addEventListener('submit',async e=>{
 if(e.target.id!=='dnaForm')return;e.preventDefault();if(busy)return;busy=true;const id=pid;
 try{const r=await api('/api/projects/'+id+'/dna','PUT',Object.fromEntries(new FormData(e.target)));await refresh(false);if(pid===id&&tab==='dna')showDNA(r);toast('Creative DNA saved')}catch(err){toast(err.message)}finally{busy=false}
});
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-dna]');if(!b||busy)return;busy=true;const id=pid;
 try{if(b.dataset.dna==='preview'){const r=await api('/api/projects/'+id+'/dna');if(pid===id&&tab==='dna')showDNA(r)}
 else if(b.dataset.dna==='apply'&&dnaReport){const r=await api('/api/projects/'+id+'/dna/apply','POST',{token:dnaReport.token});await refresh(false);if(pid===id&&tab==='dna')showDNA(r.report);toast('Updated '+r.applied+' eligible scenes')}}
 catch(err){toast(err.message)}finally{busy=false}
});
