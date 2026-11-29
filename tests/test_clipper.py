import subprocess
import pytest
from fastapi.testclient import TestClient
from clipper import validate_range, video_filter, probe

@pytest.mark.parametrize("start,end", [(0,0),(0,91),(-1,5),(float("nan"),5),(1,float("inf"))])
def test_clip_bounds(start,end):
    with pytest.raises(ValueError):
        validate_range(start,end)

def test_filters():
    assert "crop=720:1280" in video_filter("9:16","fill")
    assert "pad=1280:720" in video_filter("16:9","fit")

def test_real_clip(tmp_path, monkeypatch):
    import app
    media=tmp_path/'media';media.mkdir()
    monkeypatch.setattr(app,'DATA',tmp_path)
    monkeypatch.setattr(app,'MEDIA',media)
    monkeypatch.setattr(app,'DB',tmp_path/'studio.db')
    src=tmp_path/"source.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=blue:s=320x240:r=24:d=4",
                    "-f","lavfi","-i","sine=frequency=440:duration=4","-c:v","libx264","-c:a","aac",
                    "-shortest",str(src)],check=True)
    with TestClient(app.app,base_url="http://127.0.0.1") as c:
        assert c.get("/static/clipper.html").status_code==200
        payload={"start":"1","end":"3","aspect":"9:16","framing":"fit"}
        def send(data=payload, content=None):
            return c.post("/api/clipper/render",data=data,files={"file":("source.mp4",src.read_bytes() if content is None else content,"video/mp4")})
        assert send(dict(payload,end="99")).status_code==400
        assert send(dict(payload,end="6")).status_code==400
        assert send(content=b"not a video").status_code==400
        response=send()
        assert response.status_code==200,response.text[:200] if response.status_code!=200 else ""
        out=tmp_path/"out.mp4";out.write_bytes(response.content)
        length,_=probe(out)
        assert abs(length-2)<.2
        import timeline
        m=timeline.probe(out)
        v=next(s for s in m["streams"] if s["codec_type"]=="video")
        assert (v["width"],v["height"])==(720,1280)
        assert any(s["codec_type"]=="audio" for s in m["streams"])
