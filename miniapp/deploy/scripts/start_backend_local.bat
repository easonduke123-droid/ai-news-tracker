@echo off
set SCRIPT_DIR=%~dp0
for %%I in ("%SCRIPT_DIR%..\..\..") do set PROJECT_ROOT=%%~fI
cd /d "%PROJECT_ROOT%"
if not exist .venv (
  python -m venv .venv
)
.\.venv\Scripts\python.exe -m pip install -r miniapp\backend\requirements.txt
set MINIAPP_HOST=0.0.0.0
set MINIAPP_PORT=7070
set MINIAPP_API_KEY=
start "" http://127.0.0.1:7070/api/health
.\.venv\Scripts\python.exe miniapp\backend\server.py
