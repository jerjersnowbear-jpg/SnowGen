"""Exercise a clean virtual environment and actual server startup without paid providers."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory(prefix="snowgen install ") as tmp:
        root = Path(tmp)
        envdir = root / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(envdir)], check=True)
        python = envdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run([str(python), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=True)
        subprocess.run([str(python), "-m", "pip", "check"], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RUNWAY_", "COMFY_", "OLLAMA_"))}
        env["SNOWGEN_DATA"] = str(root / "user data")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        for attempt in range(2):
            with (root / "server.log").open("w") as log:
                server = subprocess.Popen([str(python), "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
                try:
                    for _ in range(150):
                        if server.poll() is not None:
                            raise RuntimeError("Server exited during startup")
                        try:
                            with urlopen(url + "/api/state", timeout=1) as response:
                                state = json.load(response)
                            break
                        except OSError:
                            time.sleep(.2)
                    else:
                        raise RuntimeError("Startup timeout")
                    if attempt == 0:
                        from urllib.request import Request
                        req = Request(url + "/api/projects", data=b'{"title":"Installation persistence"}', headers={"Content-Type":"application/json"}, method="POST")
                        with urlopen(req, timeout=10) as response:
                            project_id = json.load(response)["id"]
                    else:
                        assert any(p["id"] == project_id for p in state["projects"])
                    with urlopen(url + "/", timeout=5) as response:
                        assert b"SnowGen" in response.read()
                except Exception:
                    log.flush()
                    print((root / "server.log").read_text(errors="replace"))
                    raise
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()
        print("Clean install, dependency consistency, HTTP startup and restart persistence passed.")

if __name__ == "__main__":
    main()
