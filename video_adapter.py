"""ComfyUI video adapter for trusted, locally installed API workflows.
No model weights are bundled. An output node must expose a downloadable video descriptor.
"""
import os, json, time
from pathlib import Path
import httpx

def configured():
    return bool(os.getenv('COMFY_VIDEO_WORKFLOW') and Path(os.environ['COMFY_VIDEO_WORKFLOW']).is_file() and os.getenv('COMFY_VIDEO_PROMPT_NODE') and os.getenv('COMFY_VIDEO_OUTPUT_NODE'))

def generate(s,raw,reference=None):
    w=json.loads(Path(os.environ['COMFY_VIDEO_WORKFLOW']).read_text())
    prompt_node=os.environ['COMFY_VIDEO_PROMPT_NODE']; output_node=os.environ['COMFY_VIDEO_OUTPUT_NODE']; image_node=os.getenv('COMFY_VIDEO_IMAGE_NODE')
    if not isinstance(w[prompt_node]['inputs'].get('text'),str): raise ValueError('Video workflow prompt node needs inputs.text')
    w[prompt_node]['inputs']['text']=s['prompt']
    base=os.getenv('COMFY_URL','http://127.0.0.1:8188').rstrip('/')
    with httpx.Client(timeout=45) as c:
        if reference:
            if not image_node: raise ValueError('Configure COMFY_VIDEO_IMAGE_NODE for reference-based video.')
            with reference.open('rb') as f:
                r=c.post(base+'/upload/image',files={'image':(reference.name,f,'image/png')},data={'overwrite':'false','type':'input'});r.raise_for_status();item=r.json()
            w[image_node]['inputs']['image']=(item.get('subfolder','')+'/' if item.get('subfolder') else '')+item['name']
        r=c.post(base+'/prompt',json={'prompt':w});r.raise_for_status();pid=r.json()['prompt_id']
        # Local video models can take substantially longer than image generation.
        for _ in range(300):
            r=c.get(base+'/history/'+pid);r.raise_for_status();data=r.json().get(pid)
            if data:
                output=data.get('outputs',{}).get(output_node,{})
                desc=[x for key in ('videos','gifs','images') for x in output.get(key,[]) if isinstance(x,dict) and str(x.get('filename','')).lower().endswith(('.mp4','.webm','.mov','.mkv'))]
                if not desc: raise ValueError('Configured ComfyUI output node did not return a supported video file.')
                item=desc[0];n=0
                with c.stream('GET',base+'/view',params={k:item[k] for k in ('filename','subfolder','type') if k in item}) as r:
                    r.raise_for_status()
                    with raw.open('wb') as f:
                        for chunk in r.iter_bytes():
                            n+=len(chunk)
                            if n>250_000_000: raise ValueError('Video output exceeds 250 MB.')
                            f.write(chunk)
                return
            time.sleep(5)
        raise ValueError('Local video generation timed out; check ComfyUI queue before retrying.')
