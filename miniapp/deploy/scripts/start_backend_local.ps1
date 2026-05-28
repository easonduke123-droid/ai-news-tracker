$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Resolve-Path (Join-Path $scriptDir "..\..\..")
Set-Location $projectRoot

if (-not (Test-Path ".venv")) {
  python -m venv .venv
}

.\.venv\Scripts\python.exe -m pip install -r miniapp\backend\requirements.txt

$env:MINIAPP_HOST = "0.0.0.0"
$env:MINIAPP_PORT = "7070"
$env:MINIAPP_API_KEY = ""

Write-Host "Backend starting on http://127.0.0.1:7070"
.\.venv\Scripts\python.exe miniapp\backend\server.py
