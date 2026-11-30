import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import ImageFont
from pptx import Presentation
from creative_suite import Options, Source, build_package, assess

def project():
    return {"id":"example","title":"Example briefing","scenes":[{"title":"Scene one","prompt":"Show the setting","narration":"Hello there","duration":5,"approved":False}],"export":None}

def build(p, options, media_path=lambda name: Path(name)):
    return build_package(p, options, font=lambda size: ImageFont.load_default(size=size), wrap=lambda d,t,f,w:[t], media_path=media_path)

def test_package_contains_real_editable_deck_and_integrity_manifest():
    p = project()
    opts = Options(sources=[Source(author="Example",year="2025",title="Report",url="https://example.org/report")])
    with zipfile.ZipFile(io.BytesIO(build(p,opts))) as z:
        manifest=json.loads(z.read("manifest.json"))
        for name, meta in manifest["files"].items():
            assert hashlib.sha256(z.read(name)).hexdigest()==meta["sha256"]
            assert len(z.read(name))==meta["bytes"]
        deck=Presentation(io.BytesIO(z.read("presentation.pptx")))
        assert len(deck.slides)==3
        assert any("Hello there" in shape.text for shape in deck.slides[1].shapes if shape.has_text_frame)
        assert z.read("cover.png").startswith(b"\x89PNG")
        assert "unverified" in z.read("references.txt").decode()
        assert json.loads(z.read("quality-report.json"))["cloud_cost_cents"]==0
        assert "production.mp4" not in z.namelist()

def test_video_requires_approval_and_existing_export(tmp_path):
    p=project()
    with pytest.raises(HTTPException) as exc:
        build(p,Options(video=True))
    assert exc.value.status_code==409
    p["scenes"][0]["approved"]=True
    p["export"]="example.mp4"
    f=tmp_path/"example.mp4"
    f.write_bytes(b"test video")
    with zipfile.ZipFile(io.BytesIO(build(p,Options(video=True),lambda _:f))) as z:
        assert z.read("production.mp4")==b"test video"

def test_limits_and_sources():
    p=project()
    p["scenes"]=[]
    with pytest.raises(HTTPException) as exc:
        build(p,Options())
    assert exc.value.status_code==422
    with pytest.raises(ValueError):
        Source(author="X",title="Y",url="file:///tmp/a")
    assert assess(project(),Options())["source_status"]=="unverified"

def test_voice_option_requires_narration():
    p=project()
    p["scenes"][0]["narration"]=""
    with pytest.raises(HTTPException) as exc:
        build(p,Options(voice=True))
    assert exc.value.status_code==422
