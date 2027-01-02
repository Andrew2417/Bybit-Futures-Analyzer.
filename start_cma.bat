@echo off
REM Быстрый запуск CMA на Windows
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
set OFFLINE=
if "%~1"=="--offline-demo" set OFFLINE=--offline-demo
echo CMA: http://127.0.0.1:8000
python -m cma serve --host 0.0.0.0 --port 8000 %OFFLINE%
pause
