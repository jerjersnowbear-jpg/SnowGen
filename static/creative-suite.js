"use strict";
const el = id => document.getElementById(id);
let projects = [];
function review() {
  const p = projects.find(p => p.id === el("project").value);
  el("download").disabled = !p || p.scene_count < 1 || p.scene_count > 24;
  el("voice").disabled = !p || !p.voice_available;
  el("video").disabled = !p || !p.video_available;
  for (const id of ["voice","video"]) if (el(id).disabled) el(id).checked = false;
  el("review").textContent = p ? p.scene_count + " scenes · " + p.approved_count + " approved\n" + p.warnings.join("\n") : "Create a project in Studio first.";
}
async function load() {
  try {
    const response = await fetch("/api/suite/projects");
    if (!response.ok) throw Error("Could not load projects");
    projects = await response.json();
    for (const p of projects) {
      const option = document.createElement("option");
      option.value = p.id; option.textContent = p.title; el("project").append(option);
    }
    review();
  } catch (e) { el("status").textContent = e.message; }
}
el("project").addEventListener("change", review);
el("package").addEventListener("submit", async e => {
  e.preventDefault();
  el("download").disabled = true;
  el("status").textContent = "Creating local package…";
  try {
    const sources = el("sources").value.split("\n").filter(s=>s.trim()).map((line,i)=>{
      const parts = line.split("|").map(x=>x.trim());
      if (parts.length !== 4 || parts.some(x=>!x)) throw Error("Reference line "+(i+1)+" must have four fields.");
      const [author,year,title,url] = parts; return {author,year,title,url};
    });
    const response = await fetch("/api/suite/projects/"+encodeURIComponent(el("project").value)+"/package", {
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sources,voice:el("voice").checked,video:el("video").checked})
    });
    if (!response.ok) {
      const data = await response.json().catch(()=>({}));
      throw Error(typeof data.detail==="string" ? data.detail : "Export rejected. Check references and project limits.");
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a"); link.href=url; link.download="snowgen-creative-package.zip"; document.body.append(link); link.click(); link.remove(); setTimeout(()=>URL.revokeObjectURL(url),30000);
    el("status").textContent="Package created. Review all outputs before publication.";
  } catch(error) { el("status").textContent=error.message; }
  finally { review(); }
});
load();
