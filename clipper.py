"""Local source-video clipping. No model calls, uploads to third parties or publishing."""
import json
import math
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Literal

from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

MAX_BYTES = 200_000_000
MAX_SOURCE_SECONDS = 7200
MAX_CLIP_SECONDS = 90
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720)}
SLOT = threading.BoundedSemaphore(1)

def validate_range(start, end):
    if not all(math.isfinite(x) for x in (start, end)):
        raise ValueError("Timestamps must be finite.")
    if start < 0 or end > MAX_SOURCE_SECONDS or not 1 <= end - start <= MAX_CLIP_SECONDS:
        raise ValueError("Choose a 1–90 second clip within the first two hours.")

def video_filter(aspect, framing):
    w, h = SIZES[aspect]
    if framing == "fill":
        layout = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    else:
        layout = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
    return layout + ",setsar=1,fps=24,format=yuv420p"

def probe(src):
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
         "-f", "mov", "-show_format", "-show_streams", "-of", "json", str(src)],
        check=True, capture_output=True, timeout=25)
    m = json.loads(raw.stdout)
    duration = float(m["format"]["duration"])
    videos = [s for s in m["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
    if not math.isfinite(duration) or not 0 < duration <= MAX_SOURCE_SECONDS or not videos:
        raise ValueError("Expected an MP4 video up to two hours long.")
    v = videos[0]
    if not 0 < int(v["width"]) * int(v["height"]) <= 16_777_216:
        raise ValueError("Source resolution exceeds the supported limit.")
    return duration, v["index"]

def register(app):
    @app.post("/api/clipper/render")
    def render(file: UploadFile = File(...), start: float = Form(...),
               end: float = Form(...), aspect: Literal["9:16","16:9","1:1"] = Form("9:16"),
               framing: Literal["fit","fill"] = Form("fit")):
        try:
            validate_range(start, end)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise HTTPException(503, "Install FFmpeg and FFprobe to render clips.")
        if not SLOT.acquire(blocking=False):
            raise HTTPException(429, "Another clip is rendering. Try again when it finishes.")
        directory = None
        handed_off = False
        try:
            directory = Path(tempfile.mkdtemp(prefix="snowgen-clip-"))
            src, out = directory / "source.mp4", directory / "clip.mp4"
            n = 0
            with src.open("wb") as f:
                while chunk := file.file.read(1024 * 1024):
                    n += len(chunk)
                    if n > MAX_BYTES:
                        raise HTTPException(413, "MP4 upload limit is 200 MB.")
                    f.write(chunk)
            with src.open("rb") as f:
                if f.read(12)[4:8] != b"ftyp":
                    raise HTTPException(400, "Upload a standard MP4 file.")
            try:
                duration, index = probe(src)
                if end > duration + .001:
                    raise HTTPException(400, "Clip end exceeds source duration.")
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                     "-protocol_whitelist", "file", "-threads", "2", "-f", "mov",
                     "-ss", str(start), "-i", str(src), "-t", str(end-start),
                     "-map", f"0:{index}", "-map", "0:a:0?", "-sn", "-dn",
                     "-filter_threads", "2", "-vf", video_filter(aspect, framing),
                     "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "21",
                     "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
                     "-map_metadata", "-1", "-map_chapters", "-1",
                     "-movflags", "+faststart", str(out)],
                    check=True, capture_output=True, timeout=240)
                actual, _ = probe(out)
                if abs(actual - (end-start)) > .35:
                    raise ValueError("Rendered duration does not match selection.")
            except (subprocess.SubprocessError, ValueError, KeyError, TypeError, OSError) as e:
                raise HTTPException(400, "Could not render a valid clip from this MP4.") from e
            src.unlink()
            response = FileResponse(out, media_type="video/mp4", filename="snowgen-clip.mp4",
                                    background=BackgroundTask(shutil.rmtree, directory, ignore_errors=True))
            handed_off = True
            return response
        finally:
            SLOT.release()
            if directory is not None and not handed_off:
                shutil.rmtree(directory, ignore_errors=True)
