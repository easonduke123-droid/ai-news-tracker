@echo off
set SCRIPT_DIR=%~dp0
cd /d "%SCRIPT_DIR%"
python -m pip install -r requirements.txt >nul
start "" http://127.0.0.1:5050
python web_app.py
