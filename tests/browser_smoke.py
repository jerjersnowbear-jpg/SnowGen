"""Real Chromium, real local HTTP server, real FFmpeg; no provider credentials."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'browser-evidence'
EVIDENCE.mkdir(exist_ok=True)


def main():
    with tempfile.TemporaryDirectory() as data, socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        sock.close()
        url = f'http://127.0.0.1:{port}'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('RUNWAY_', 'COMFY_', 'OLLAMA_'))}
        env['SNOWGEN_DATA'] = data
        with (EVIDENCE / 'server.log').open('w') as log:
            server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', str(port)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        with urlopen(url + '/api/state', timeout=1) as r:
                            if r.status == 200:
                                break
                    except OSError:
                        time.sleep(.2)
                else:
                    raise RuntimeError('Server did not start')
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    context = browser.new_context(accept_downloads=True, viewport={'width': 1440, 'height': 1000})
                    context.tracing.start(screenshots=True, snapshots=True, sources=True)
                    page = context.new_page()
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    try:
                        page.goto(url)
                        page.locator('#newTop').click()
                        page.locator('#newForm [name=title]').fill('Browser release gate')
                        page.locator('#newForm [name=aspect]').select_option('1:1')
                        page.get_by_role('button', name='Create production').click()
                        expect(page.get_by_role('heading', name='Browser release gate')).to_be_visible()
                        page.locator('#sceneForm [name=title]').fill('Verified scene')
                        page.locator('#sceneForm [name=prompt]').fill('A blue garden')
                        page.locator('#sceneForm [name=narration]').fill('A real browser test.')
                        page.locator('#sceneForm [name=duration]').fill('2')
                        page.get_by_role('button', name='Save scene').click()
                        expect(page.locator('#toast')).to_have_text('Scene saved')
                        page.locator('[data-tab=dna]').click()
                        page.locator('#dnaForm [name=visual_style]').fill('Crayon illustration')
                        page.get_by_role('button', name='Save rules and preview').click()
                        page.get_by_role('button', name='Apply to eligible scenes').click()
                        expect(page.locator('#toast')).to_have_text('Updated 1 eligible scenes')
                        page.locator('[data-tab=studio]').click()
                        expect(page.locator('#sceneForm [name=prompt]')).to_have_value(__import__('re').compile('Crayon illustration'))
                        page.locator('[data-engine=local]').click()
                        approve = page.locator('[data-action=approve]')
                        expect(approve).to_be_enabled(timeout=120000)
                        approve.click()
                        export = page.locator('[data-action=export]')
                        expect(export).to_be_enabled()
                        export.click()
                        download = page.get_by_role('link', name='Download MP4', exact=True)
                        expect(download).to_be_visible(timeout=120000)
                        with page.expect_download() as event:
                            download.click()
                        target = EVIDENCE / 'production.mp4'
                        event.value.save_as(target)
                        assert target.stat().st_size > 1000
                        subprocess.run(['ffprobe', '-v', 'error', '-show_streams', str(target)], check=True, stdout=subprocess.DEVNULL)
                        page.reload()
                        expect(page.get_by_role('heading', name='Browser release gate')).to_be_visible()
                        expect(page.get_by_role('link', name='Download MP4', exact=True)).to_be_visible()
                        assert not errors, errors
                    finally:
                        page.screenshot(path=EVIDENCE / 'final.png', full_page=True)
                        context.tracing.stop(path=EVIDENCE / 'trace.zip')
                        browser.close()
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == '__main__':
    main()
