@echo off
cd /d "%~dp0"
where python >nul 2>&1 || (echo Install Python and add it to PATH. & pause & exit /b 1)
where ffmpeg >nul 2>&1 || echo WARNING: FFmpeg is missing. Local render will be unavailable.
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Open http://127.0.0.1:8000 in your browser.
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto fail
exit /b 0
:fail
echo Setup or startup failed. Review the message above.
pause
exit /b 1
