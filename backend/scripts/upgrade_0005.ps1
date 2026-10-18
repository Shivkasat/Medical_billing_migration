# D34 - backup the real Postgres DB, then `alembic upgrade head` (0003 -> 0005 = new tables `customers` + `doctors`, then 2 nullable columns on `sales`).
# Run from backend\ with the venv active:   .\scripts\upgrade_0005.ps1
#   -ShowSql     only print the SQL 0003 -> 0005 would run (offline mode, NO connection, nothing is written) and stop
#   -BackupOnly  take the pg_dump backup and stop
# It reads DATABASE_URL from backend\.env (the password is never printed). Needs pg_dump on PATH.
# 0004 = two create_table; 0005 = ADD COLUMN doctor_name / doctor_reg_no on sales (nullable, no backfill). Nothing is dropped.
param([switch]$ShowSql, [switch]$BackupOnly)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)   # backend\

if ($ShowSql) {
    python -m alembic upgrade 0003:0005 --sql
    exit $LASTEXITCODE
}

$line = Get-Content .env | Where-Object { $_ -match '^\s*DATABASE_URL\s*=' } | Select-Object -First 1
if (-not $line) { throw "DATABASE_URL not found in backend\.env" }
$url = ($line -replace '^\s*DATABASE_URL\s*=\s*', '').Trim().Trim('"').Trim("'")
if ($url -notmatch '^postgres') { throw "DATABASE_URL is not Postgres - this script is for the real Postgres DB. Stopping." }
$pgUrl = $url -replace '^postgres(ql)?(\+\w+)?://', 'postgresql://'

if (-not (Get-Command pg_dump -ErrorAction SilentlyContinue)) { throw "pg_dump not found on PATH - install the PostgreSQL client tools or add them to PATH." }
New-Item -ItemType Directory -Force -Path backups | Out-Null
$file = "backups\before_0005_{0}.dump" -f (Get-Date -Format "yyyyMMdd_HHmmss")
pg_dump --format=custom --file $file $pgUrl
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed - NOT upgrading." }
$size = (Get-Item $file).Length
if ($size -lt 1024) { throw "Backup file is suspiciously small ($size bytes) - NOT upgrading." }
Write-Host "Backup OK: $file ($size bytes)"
if ($BackupOnly) { exit 0 }

Write-Host "--- alembic current (before)"
python -m alembic current
Write-Host "--- alembic upgrade head"
python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "alembic upgrade failed - the backup is $file" }
Write-Host "--- alembic current (expect 0005 (head))"
python -m alembic current
Write-Host "--- alembic check (expect: No new upgrade operations detected)"
python -m alembic check
Write-Host "--- check_models (expect: no differences)"
python -m scripts.check_models
