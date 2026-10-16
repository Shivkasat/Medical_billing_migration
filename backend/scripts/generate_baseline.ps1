<#
.SYNOPSIS
  K39 - generate the ONE baseline Alembic revision (0001) from the current models. Touches NO real database.

.DESCRIPTION
  Run once, from anywhere:   powershell -File backend\scripts\generate_baseline.ps1
  (or from backend\ with your venv active:  .\scripts\generate_baseline.ps1)

    1. refuses to run if backend\alembic\versions already has a revision file (the baseline is made once)
    2. points DATABASE_URL at a brand-new EMPTY scratch SQLite file in %TEMP% (for this process only; your
       backend\.env and your real database are not used) and runs
         python -m alembic revision --autogenerate -m baseline --rev-id 0001
    3. on that same scratch file: alembic upgrade head, then alembic check   (proves the generated file runs
       and matches the models, SQLite only)
    4. deletes the scratch file and restores the environment variables it changed

  It does NOT stamp or upgrade any real database. Review backend\alembic\versions\0001_baseline.py before using it
  (backend\README.md section 1s lists the next steps: check_models, alembic check, alembic stamp).

.PARAMETER Python  Python to use. Default: the active venv's python, else backend\venv, backend\.venv, <repo>\.venv, <repo>\venv.
#>
param(
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
$backend  = Split-Path -Parent $PSScriptRoot
$root     = Split-Path -Parent $backend
$versions = Join-Path $backend 'alembic\versions'

if (-not (Test-Path (Join-Path $backend 'alembic.ini'))) { throw "alembic.ini not found in $backend" }

$existing = @(Get-ChildItem -Path $versions -Filter '*.py' -ErrorAction SilentlyContinue)
if ($existing.Count -gt 0) {
    throw ("alembic\versions already has revision file(s): " + ($existing.Name -join ', ') + ". The baseline is generated only once; nothing was changed.")
}

if (-not $Python) {
    if ($env:VIRTUAL_ENV) {
        $Python = 'python'
    } else {
        foreach ($c in @((Join-Path $backend 'venv'), (Join-Path $backend '.venv'), (Join-Path $root '.venv'), (Join-Path $root 'venv'))) {
            $p = Join-Path $c 'Scripts\python.exe'
            if (Test-Path $p) { $Python = $p; break }
        }
    }
    if (-not $Python) { $Python = 'python' }
}

function Invoke-Alembic([string[]]$AlembicArgs) {
    Write-Host ("> python -m alembic " + ($AlembicArgs -join ' ')) -ForegroundColor Cyan
    & $Python -m alembic @AlembicArgs
    if ($LASTEXITCODE -ne 0) { throw ("alembic " + ($AlembicArgs -join ' ') + " failed (exit code $LASTEXITCODE).") }
}

$scratch = Join-Path ([IO.Path]::GetTempPath()) ('billing_baseline_scratch_' + [guid]::NewGuid().ToString('N') + '.db')
$url     = 'sqlite:///' + ($scratch -replace '\\', '/')

$names = @('DATABASE_URL', 'SECRET_KEY', 'APP_ENV', 'SENTRY_DSN')
$saved = @{}
foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }

Push-Location $backend
try {
    $env:DATABASE_URL = $url
    $env:SECRET_KEY   = 'baseline-scratch-key-not-a-secret'
    $env:APP_ENV      = 'development'
    $env:SENTRY_DSN   = ''
    Write-Host "Scratch database (empty, throw-away): $scratch" -ForegroundColor Yellow

    Invoke-Alembic @('revision', '--autogenerate', '-m', 'baseline', '--rev-id', '0001')
    Invoke-Alembic @('upgrade', 'head')
    Invoke-Alembic @('check')

    Write-Host ''
    Write-Host 'Baseline generated: backend\alembic\versions\0001_baseline.py' -ForegroundColor Green
    Write-Host 'It ran on the scratch SQLite file and matches the models there. Nothing was changed in any real database.' -ForegroundColor Green
    Write-Host 'Next: open the file and review it, then follow backend\README.md section 1s (check_models, alembic check, stamp).'
}
finally {
    Pop-Location
    foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') }
    if (Test-Path $scratch) { Remove-Item -LiteralPath $scratch -Force -ErrorAction SilentlyContinue }
}
