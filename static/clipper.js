"use strict";
const el = id => document.getElementById(id);
const source = el("source"), preview = el("preview"), result = el("result");
const start = el("start"), end = el("end"), status = el("status"), render = el("render");
let sourceUrl, resultUrl, file, duration = 0, busy = false;
function clearResult() {
  if (resultUrl) URL.revokeObjectURL(resultUrl);
  resultUrl = null; result.removeAttribute("src"); result.load(); result.hidden = true;
  el("download").removeAttribute("href"); el("download").hidden = true;
}
function refresh() {
  const a = start.valueAsNumber, b = end.valueAsNumber;
  const valid = file && duration > 0 && Number.isFinite(a) && Number.isFinite(b) &&
    a >= 0 && b <= duration + .001 && b-a >= 1 && b-a <= 90;
  render.disabled = busy || !valid || !el("rights").checked;
  el("markStart").disabled = el("markEnd").disabled = busy || !duration;
  el("length").textContent = duration ? "Source: "+duration.toFixed(2)+"s | Selection: "+(b-a).toFixed(2)+"s" : "Select a video to begin.";
}
source.addEventListener("change", () => {
  clearResult(); if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  preview.removeAttribute("src"); preview.load(); duration = 0; file = source.files[0];
  if (!file || file.size > 200000000) {
    file = null; status.textContent = "Choose an MP4 no larger than 200 MB."; refresh(); return;
  }
  sourceUrl = URL.createObjectURL(file); preview.src = sourceUrl;
  status.textContent = "Loading source metadata…"; refresh();
});
preview.addEventListener("loadedmetadata", () => {
  if (!file || !Number.isFinite(preview.duration) || preview.duration > 7200) {
    duration = 0; status.textContent = "Source must be a playable video no longer than two hours.";
  } else {
    duration = preview.duration; start.value = 0;
    end.value = Math.floor(Math.min(30,duration)*100)/100;
    start.max = end.max = duration; status.textContent = "Mark your clip and select a format.";
  }
  refresh();
});
preview.addEventListener("error", () => {duration = 0; status.textContent = "Browser cannot preview this video."; refresh();});
el("markStart").onclick = () => {start.value = Math.floor(preview.currentTime*100)/100; refresh();};
el("markEnd").onclick = () => {end.value = Math.floor(preview.currentTime*100)/100; refresh();};
for (const id of ["start","end","rights"]) el(id).addEventListener("input",refresh);
el("form").addEventListener("submit", async e => {
  e.preventDefault(); refresh(); if (render.disabled) return;
  busy = true; source.disabled = true; clearResult(); refresh();
  status.textContent = "Rendering locally with FFmpeg…";
  try {
    const data = new FormData(); data.append("file",file);
    for (const id of ["start","end","aspect","framing"]) data.append(id,el(id).value);
    const response = await fetch("/api/clipper/render",{method:"POST",body:data});
    if (!response.ok) {const body=await response.json().catch(()=>({})); throw Error(typeof body.detail==="string"?body.detail:"Render failed ("+response.status+")");}
    resultUrl = URL.createObjectURL(await response.blob()); result.src=resultUrl; result.hidden=false;
    el("download").href=resultUrl; el("download").hidden=false;
    status.textContent="Clip ready. Preview or download your MP4.";
  } catch (err) {status.textContent=err.message;}
  finally {busy=false;source.disabled=false;refresh();}
});
window.addEventListener("pagehide",()=>{if(sourceUrl)URL.revokeObjectURL(sourceUrl);if(resultUrl)URL.revokeObjectURL(resultUrl);});
refresh();
