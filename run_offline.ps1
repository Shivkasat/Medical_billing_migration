<#
.SYNOPSIS
  Offline / single-counter launcher (Step 10b): builds the React app if needed, then runs the FastAPI backend.

.DESCRIPTION
  Run from the repo root (double-click run_offline.bat, or:  powershell -File .\run_offline.ps1)
    1. finds a Python venv that has uvicorn + fastapi (backend\.venv, backend\venv, .venv, venv);
       none found -> creates backend\venv and installs backend\requirements.txt (needs internet once)
    2. backend\.env missing -> copies .env.example and stops so you can fill it in
    3. frontend\dist\index.html missing, or frontend sources newer than it, or -ForceBuild -> npm ci/install + npm run build
       (no Node on this machine but dist\ exists -> the existing build is used; D7: customers do not need Node)
    4. starts ONE uvicorn process (no --reload) on 127.0.0.1:<Port>; -Lan binds 0.0.0.0 instead

  It does not create / migrate the database and does not touch the old Flask app.

.PARAMETER Port       Port to listen on (default 8000).
.PARAMETER Lan        Listen on all network cards (0.0.0.0) so other PCs on the shop LAN can open it.
.PARAMETER SkipBuild  Never build (use frontend\dist as it is; stop if it is missing).
.PARAMETER ForceBuild Always rebuild the frontend first.
#>
param(
    [int]$Port = 8000,
    [switch]$Lan,
    [switch]$SkipBuild,
    [switch]$ForceBuild
)

$ErrorActionPreference = 'Stop'
$root     = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend  = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$distIdx  = Join-Path $frontend 'dist\index.html'

function Stop-Launcher([string]$Message) {
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

if ($SkipBuild -and $ForceBuild) { Stop-Launcher '-SkipBuild and -ForceBuild cannot be used together.' }
if (-not (Test-Path (Join-Path $backend 'app\main.py'))) { Stop-Launcher "backend\app\main.py not found. Run this script from the repo root ($root)." }

# ---- 1. Python venv ---------------------------------------------------------
function Test-VenvPython([string]$PythonExe) {
    if (-not (Test-Path $PythonExe)) { return $false }
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'   # Windows PowerShell 5.1: stderr of a native command must not become a terminating error
    try {
        & $PythonExe -c "import uvicorn, fastapi" 2>$null
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $saved
    }
}

$py = $null
foreach ($dir in @((Join-Path $backend '.venv'), (Join-Path $backend 'venv'), (Join-Path $root '.venv'), (Join-Path $root 'venv'))) {
    $candidate = Join-Path $dir 'Scripts\python.exe'
    if (Test-VenvPython $candidate) { $py = $candidate; break }
}
if (-not $py) {
    Write-Host 'No Python venv with uvicorn + fastapi found - creating backend\venv (needs internet once) ...' -ForegroundColor Yellow
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if (-not $sysPy) { Stop-Launcher 'Python is not installed or not on PATH (https://www.python.org/downloads/ - tick "Add python.exe to PATH").' }
    & $sysPy.Source -m venv (Join-Path $backend 'venv')
    if ($LASTEXITCODE -ne 0) { Stop-Launcher 'python -m venv failed.' }
    $py = Join-Path $backend 'venv\Scripts\python.exe'
    & $py -m pip install -r (Join-Path $backend 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { Stop-Launcher 'pip install -r backend\requirements.txt failed (internet?).' }
}
Write-Host "Python : $py"

# ---- 2. backend\.env --------------------------------------------------------
$envFile = Join-Path $backend '.env'
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $backend '.env.example') $envFile
    Stop-Launcher "backend\.env did not exist - created it from .env.example. Open it, set SECRET_KEY and DATABASE_URL (see the comments inside), then run this again."
}

# ---- 3. frontend build ------------------------------------------------------
$needBuild = $false
$why = ''
if ($ForceBuild) {
    $needBuild = $true; $why = '-ForceBuild'
} elseif (-not (Test-Path $distIdx)) {
    $needBuild = $true; $why = 'frontend\dist is missing'
} elseif (-not $SkipBuild) {
    $distTime = (Get-Item $distIdx).LastWriteTime
    $watch = @()
    foreach ($name in @('index.html', 'package.json', 'package-lock.json', 'vite.config.ts', 'tsconfig.json')) {
        $p = Join-Path $frontend $name
        if (Test-Path $p) { $watch += (Get-Item $p) }
    }
    $srcDir = Join-Path $frontend 'src'
    if (Test-Path $srcDir) { $watch += @(Get-ChildItem -Path $srcDir -Recurse -File) }
    $newer = $watch | Where-Object { $_.LastWriteTime -gt $distTime } | Select-Object -First 1
    if ($newer) { $needBuild = $true; $why = "$($newer.Name) is newer than frontend\dist" }
}

if ($needBuild -and $SkipBuild) {
    Stop-Launcher 'frontend\dist\index.html is missing and -SkipBuild was given. Build once (cd frontend; npm ci; npm run build) or copy a built frontend\dist here.'
}
if ($needBuild) {
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npm) {
        if (Test-Path $distIdx) {
            Write-Host "Build needed ($why) but Node / npm is not installed - using the existing frontend\dist." -ForegroundColor Yellow
            $needBuild = $false
        } else {
            Stop-Launcher 'frontend\dist is missing and Node / npm is not installed. Install Node 18+ (https://nodejs.org) and run again, or copy a built frontend\dist from another machine.'
        }
    }
}
if ($needBuild) {
    Write-Host "Building frontend ($why) ..." -ForegroundColor Cyan
    Push-Location $frontend
    try {
        if (Test-Path 'package-lock.json') { & $npm.Source ci } else { & $npm.Source install }
        if ($LASTEXITCODE -ne 0) { Stop-Launcher 'npm install failed (internet?).' }
        & $npm.Source run build
        if ($LASTEXITCODE -ne 0) { Stop-Launcher 'npm run build failed - see the errors above.' }
    } finally {
        Pop-Location
    }
}
if (-not (Test-Path $distIdx)) { Stop-Launcher 'frontend\dist\index.html still missing after the build step.' }

# ---- 4. uvicorn -------------------------------------------------------------
$bindHost = '127.0.0.1'
if ($Lan) { $bindHost = '0.0.0.0' }
Write-Host ''
Write-Host "Starting on http://localhost:$Port  (bind $bindHost) - press Ctrl+C to stop." -ForegroundColor Green
if ($Lan) { Write-Host "LAN mode: other PCs on the network open http://<this-PC-IP>:$Port" }
Push-Location $backend
try {
    & $py -m uvicorn app.main:app --host $bindHost --port $Port
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
