"""Cross-media production exports. No external requests or paid generation."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import zipfile
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

MAX_VIDEO = 80_000_000
LIMIT = threading.BoundedSemaphore(1)

class Source(BaseModel):
    author: str = Field(min_length=1, max_length=200)
    year: str = Field(default="n.d.", pattern=r"^(n\.d\.|[0-9]{4})$")
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=1000)

    @field_validator("url")
    @classmethod
    def check_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in value):
            raise ValueError("Use a public-format HTTP(S) URL without credentials")
        return value

class Options(BaseModel):
    sources: list[Source] = Field(default_factory=list, max_length=20)
    voice: bool = False
    video: bool = False

def clean(value):
    # OOXML and graphics cannot represent XML-invalid control characters.
    return "".join(c for c in str(value or "") if c in "\n\t" or (32 <= ord(c) <= 0xD7FF) or (0xE000 <= ord(c) <= 0xFFFD) or (0x10000 <= ord(c) <= 0x10FFFF))

def source_lines(options):
    return [f"{clean(s.author)}. ({s.year}). {clean(s.title)}. {s.url}" for s in options.sources]

def assess(project, options):
    scenes = project.get("scenes", [])
    warnings = []
    if not options.sources:
        warnings.append("No sources supplied; factual claims are unverified.")
    else:
        warnings.append("Source metadata supplied by user; URLs and claims were not verified.")
    if not scenes:
        warnings.append("No scenes available.")
    for i, s in enumerate(scenes, 1):
        if not clean(s.get("narration")).strip():
            warnings.append(f"Scene {i}: no narration.")
        if not s.get("approved"):
            warnings.append(f"Scene {i}: not approved.")
        if len(clean(s.get("narration")).split()) > float(s.get("duration", 5)) * 2.5:
            warnings.append(f"Scene {i}: narration may exceed duration.")
    return {"scene_count": len(scenes), "approved_count": sum(bool(s.get("approved")) for s in scenes), "warnings": warnings, "source_status": "unverified", "cloud_cost_cents": 0, "voice_available": bool(shutil.which("espeak-ng") or shutil.which("espeak")), "video_available": bool(project.get("export")) and bool(scenes) and all(s.get("approved") for s in scenes)}

def make_deck(project, options):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    def slide(title, body):
        page = deck.slides.add_slide(deck.slide_layouts[6])
        bg = page.background.fill
        bg.solid()
        bg.fore_color.rgb = RGBColor(17, 29, 48)
        for value, y, height, size, color in [(title, .6, 1.4, 30, RGBColor(131, 231, 236)), (body, 2.1, 4.8, 22, RGBColor(242, 247, 250))]:
            frame = page.shapes.add_textbox(Inches(.7), Inches(y), Inches(11.9), Inches(height)).text_frame
            frame.word_wrap = True
            frame.text = value
            for p in frame.paragraphs:
                p.font.name = "Arial"
                p.font.size = Pt(size)
                p.font.color.rgb = color
        return page
    slide(clean(project.get("title"))[:100], "Production briefing\nEditable presentation | Draft for review")
    for i, s in enumerate(project["scenes"], 1):
        body = clean(s.get("narration") or s.get("prompt") or "No content yet")
        # Keep slides readable, preserving the full original text in script.txt.
        chunks = [body[j:j+650] for j in range(0, len(body), 650)]
        for n, chunk in enumerate(chunks, 1):
            title = f"{i:02d} | {clean(s.get('title'))[:85]}"
            if len(chunks) > 1:
                title += f" ({n}/{len(chunks)})"
            slide(title, chunk)
    lines = source_lines(options)
    if not lines:
        slide("References", "No references supplied. Verify claims before publication.")
    else:
        for i, line in enumerate(lines, 1):
            # Include the full source metadata separately in references.json.
            slide(f"Reference {i} | Unverified", line[:650])
    out = BytesIO()
    deck.save(out)
    return out.getvalue()

def make_graphic(project, font, wrap):
    image = Image.new("RGB", (1280, 720), "#102238")
    draw = ImageDraw.Draw(image)
    draw.polygon([(0,720),(0,560),(350,300),(590,520),(910,250),(1280,560),(1280,720)], fill="#21465d")
    draw.rectangle((60,60,1220,660), outline="#75d7dc", width=3)
    draw.text((100,100), "SNOWGEN / PRODUCTION", font=font(32), fill="#8fe9e6")
    for i, line in enumerate(wrap(draw, clean(project.get("title"))[:100], font(64), 1080)[:5]):
        draw.text((100,190+i*78), line, font=font(64), fill="white")
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()

def make_voice(text):
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        raise HTTPException(409, "Install eSpeak NG for offline synthetic narration.")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "voice.wav"
        try:
            subprocess.run([exe, "-s", "150", "-w", str(path), "--stdin"], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=True)
            if not path.is_file() or path.stat().st_size > 35_000_000:
                raise ValueError("Missing or oversized audio")
            return path.read_bytes()
        except (OSError, subprocess.SubprocessError, ValueError):
            raise HTTPException(422, "Offline narration failed or exceeded limits.")

def build_package(project, options, *, font, wrap, media_path):
    scenes = project.get("scenes", [])
    if not 1 <= len(scenes) <= 24:
        raise HTTPException(422, "Select a project with 1 to 24 scenes.")
    title = clean(project.get("title"))
    script = "\n\n".join(f"{i:02d}. {clean(s.get('title'))} ({s.get('duration', 0)} seconds)\nVisual: {clean(s.get('prompt'))}\nNarration: {clean(s.get('narration'))}" for i, s in enumerate(scenes, 1))
    narration = "\n\n".join(clean(s.get("narration")) for s in scenes).strip()
    report = assess(project, options)
    if len(script) > 65000:
        raise HTTPException(422, "Project text exceeds export limit.")
    if options.voice and (not narration or len(narration) > 6000):
        raise HTTPException(422, "Offline narration requires 1 to 6000 characters.")
    entries = {
        "script.txt": (title+"\n\n"+script).encode(),
        "presentation.pptx": make_deck(project, options),
        "cover.png": make_graphic(project, font, wrap),
        "social-draft.txt": (title+"\n\n"+narration[:1000]+"\n\nDraft: review accuracy and rights before publishing.").encode(),
        "references.txt": ("User-supplied APA-style metadata; not verified.\n\n"+"\n".join(source_lines(options))).encode(),
        "references.json": json.dumps([s.model_dump() for s in options.sources], ensure_ascii=False, indent=2).encode(),
        "quality-report.json": json.dumps(report, indent=2).encode(),
    }
    if options.voice:
        entries["narration.wav"] = make_voice(narration)
    if options.video:
        if not report["video_available"]:
            raise HTTPException(409, "Render and approve the existing video before including it.")
        name = project["export"]
        if not name.endswith(".mp4"):
            raise HTTPException(409, "Expected an MP4 export.")
        with media_path(name).open("rb") as handle:
            video = handle.read(MAX_VIDEO+1)
        if len(video) > MAX_VIDEO:
            raise HTTPException(413, "Video exceeds 80 MB package limit; download it separately.")
        entries["production.mp4"] = video
    manifest = {"format": "snowgen-creative-package-v1", "project_id": project.get("id"), "draft": True, "source_status": "unverified", "files": {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for name, data in entries.items()}}
    out = BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for name, data in entries.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return out.getvalue()

def register(app, g):
    @app.get("/creative-suite")
    def suite_page():
        return FileResponse(g["ROOT"] / "static" / "creative-suite.html")

    @app.get("/api/suite/projects")
    def suite_projects():
        with g["LOCK"], g["db"]() as c:
            return [{"id": p["id"], "title": p["title"], **assess(p, Options())} for p in g["all_rows"]("projects", c)]

    @app.post("/api/suite/projects/{pid}/package")
    def suite_package(pid: str, options: Options):
        if not LIMIT.acquire(blocking=False):
            raise HTTPException(429, "A creative export is already running.")
        try:
            with g["LOCK"], g["db"]() as c:
                project = g["get"]("projects", pid, c)
            data = build_package(project, options, font=g["font"], wrap=g["wrap"], media_path=g["path"])
            return Response(data, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="snowgen-creative-package.zip"'})
        finally:
            LIMIT.release()
