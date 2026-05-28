$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Resolve-Path (Join-Path $scriptDir "..")
Set-Location $projectRoot

if (-not (Test-Path ".venv-build")) {
  python -m venv .venv-build
}

$py = ".\.venv-build\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt -r windows_dist\requirements-build.txt

$localWxauto = Join-Path $projectRoot "SetupPackages\wxauto-main"
if (Test-Path (Join-Path $localWxauto "pyproject.toml")) {
  & $py -m pip install $localWxauto
}

& $py -m PyInstaller --noconfirm windows_dist\ai_news_tracker.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed with exit code $LASTEXITCODE" }

$releaseDir = "release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$zipPath = Join-Path $releaseDir "AI-News-Tracker-win64.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Compress-Archive -Path "dist\AI-News-Tracker\*" -DestinationPath $zipPath
if ($LASTEXITCODE -ne 0) { throw "Archive step failed with exit code $LASTEXITCODE" }

Write-Host "Build done: $zipPath"
