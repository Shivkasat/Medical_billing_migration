<#
.SYNOPSIS
  Exercises the S2b database lifecycle on Windows with a PostgreSQL 16 zip you downloaded (nothing is installed, no service).

.DESCRIPTION
  Uses a scratch folder (default %TEMP%\medverse-dev-stack) as the Medverse home, port 54329 on 127.0.0.1, and the
  `python -m app.desktop` commands. Steps: fresh start -> app serves -> second start changes nothing -> backup/verify/restore drill
  -> restart keeps data -> hard-kill PostgreSQL then recover -> hard-kill the app -> engine survives a PostgreSQL restart
  -> restore into a new database and replace-live -> (optional) folder permissions and the real pytest file.
  Prints PASS or FAIL per step and saves everything (no passwords are ever printed) to %TEMP%\medverse-dev-stack-report.txt.

.PARAMETER PgBin     Folder with initdb.exe and pg_ctl.exe, e.g. C:\pgsql\bin (from the EDB "binaries" zip, version 16).
.PARAMETER WorkDir   Scratch Medverse home. Default %TEMP%\medverse-dev-stack
.PARAMETER Python    python.exe with the backend requirements installed. Default: backend\.venv\Scripts\python.exe, else `python`.
.PARAMETER Fresh     Delete WorkDir first (stops a leftover server of this scratch home).
.PARAMETER WithAcl   Also run the folder-permission step (needs an elevated "Run as administrator" PowerShell).
.PARAMETER RunPytest Also run backend\tests\test_desktop_pg_real.py against this PostgreSQL.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PgBin,
    [string]$WorkDir = (Join-Path $env:TEMP "medverse-dev-stack"),
    [int]$Port = 54329,
    [string]$Python = "",
    [switch]$Fresh,
    [switch]$WithAcl,
    [switch]$RunPytest
)

$ErrorActionPreference = "Continue"      # native programs write INFO lines to stderr; exit codes are checked by hand
$Backend = Split-Path -Parent $PSScriptRoot
$Report = Join-Path $env:TEMP "medverse-dev-stack-report.txt"
$AppPort = 8470
$script:Results = @()
$script:AppProc = $null

Start-Transcript -Path $Report -Force | Out-Null
Write-Host "Medverse S2b dev stack test - $(Get-Date -Format s)"
Write-Host "PgBin=$PgBin  WorkDir=$WorkDir  Port=$Port  Backend=$Backend"

# ---------- checks before anything runs ----------
if (-not $Python) {
    $venv = Join-Path $Backend ".venv\Scripts\python.exe"
    $Python = if (Test-Path $venv) { $venv } else { (Get-Command python -ErrorAction SilentlyContinue).Source }
}
if (-not $Python -or -not (Test-Path $Python)) { Write-Host "STOP: no python.exe found. Pass -Python <path>." -ForegroundColor Red; Stop-Transcript | Out-Null; exit 2 }
foreach ($exe in "initdb.exe", "pg_ctl.exe", "postgres.exe", "pg_dump.exe", "pg_restore.exe") {
    if (-not (Test-Path (Join-Path $PgBin $exe))) { Write-Host "STOP: $exe not found in $PgBin" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 2 }
}
Write-Host ("PostgreSQL: " + (& (Join-Path $PgBin "postgres.exe") --version))
& $Python -c "import sqlalchemy, psycopg2, alembic, fastapi, uvicorn" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "STOP: the Python at $Python lacks the backend packages (pip install -r backend\requirements.txt)." -ForegroundColor Red; Stop-Transcript | Out-Null; exit 2 }
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "Running elevated (administrator): $IsAdmin"

$env:MEDVERSE_HOME = $WorkDir
$env:MEDVERSE_PG_BIN = $PgBin
$env:MEDVERSE_PG_PORT = "$Port"
$env:DEPLOY_MODE = "single"
$env:PYTHONPATH = $Backend
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
Remove-Item Env:SECRET_KEY -ErrorAction SilentlyContinue
Set-Location $Backend

# ---------- helpers ----------
function Cli {
    param([string[]]$A)
    $out = & $Python -m app.desktop @A 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $out | ForEach-Object { Write-Host "    $_" }
    return [pscustomobject]@{ Code = $code; Text = ($out -join "`n") }
}
function Marker {
    param([string]$Mode, [string]$Name, [string]$Db = "")
    $a = @("scripts\dev_marker.py", $Mode, $Name)
    if ($Db) { $a += @("--db", $Db) }
    $out = & $Python @a 2>&1 | ForEach-Object { "$_" }
    $out | ForEach-Object { Write-Host "    $_" }
    return ($LASTEXITCODE -eq 0)
}
function Step {
    param([string]$Name, [scriptblock]$Body)
    Write-Host "`n=== $Name" -ForegroundColor Cyan
    $ok = $false
    try {
        $res = @(& $Body)                                    # only an explicit last value of $true counts as a pass
        $ok = ($res.Count -gt 0) -and ($res[-1] -is [bool]) -and $res[-1]
    } catch { Write-Host "    EXCEPTION: $_" -ForegroundColor Red }
    Write-Host ("    -> " + $(if ($ok) { "PASS" } else { "FAIL" })) -ForegroundColor $(if ($ok) { "Green" } else { "Red" })
    $script:Results += [pscustomobject]@{ Step = $Name; Result = $(if ($ok) { "PASS" } else { "FAIL" }) }
}
function Http {
    param([string]$Path)
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$AppPort$Path" -UseBasicParsing -TimeoutSec 5
        return [pscustomobject]@{ Code = [int]$r.StatusCode; Body = $r.Content }
    } catch {
        $resp = $_.Exception.Response
        if ($resp) { return [pscustomobject]@{ Code = [int]$resp.StatusCode; Body = "" } }
        return [pscustomobject]@{ Code = 0; Body = "" }
    }
}
function Start-App {
    $script:AppProc = Start-Process -FilePath $Python -ArgumentList @("-m", "app.serve") -WorkingDirectory $Backend -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $env:TEMP "medverse-dev-app.out") -RedirectStandardError (Join-Path $env:TEMP "medverse-dev-app.err")
    for ($i = 0; $i -lt 60; $i++) { Start-Sleep -Milliseconds 500; if ((Http "/healthz").Code -eq 200) { return $true } }
    return $false
}
function Stop-App {
    if ($script:AppProc -and -not $script:AppProc.HasExited) { Stop-Process -Id $script:AppProc.Id -Force -ErrorAction SilentlyContinue }
    $script:AppProc = $null
}
function PostmasterPid { return [int](Get-Content (Join-Path $WorkDir "data\pgdata\postmaster.pid") -TotalCount 1) }
function LatestBackup { return (Get-ChildItem (Join-Path $WorkDir "backups") -Filter *.dump | Sort-Object LastWriteTime | Select-Object -Last 1).FullName }

# ---------- start from a clean scratch home ----------
if ($Fresh -and (Test-Path $WorkDir)) {
    Write-Host "Removing $WorkDir (stopping a leftover server first)"
    & $Python -m app.desktop stop 2>&1 | Out-Null
    Remove-Item -Recurse -Force $WorkDir
}

Step "1. Fresh start: initdb, start, create role + database, migrate to head" {
    $r = Cli @("up")
    ($r.Code -eq 0) -and ($r.Text -match "new cluster: True") -and ($r.Text -match "OK migration: empty -> ")
}
Step "2. The application starts on the managed database; /healthz ok; Super Admin API absent" {
    $up = Start-App
    $h = Http "/healthz"
    $sa = Http "/api/superadmin/clients"
    Write-Host "    healthz=$($h.Code) $($h.Body)  superadmin=$($sa.Code)"
    $up -and ($h.Code -eq 200) -and ($sa.Code -eq 404)
}
Step "3. Stopping the app leaves the database running" {
    Stop-App
    $r = Cli @("status")
    ($r.Text -match "running=True") -and ($r.Text -match "ready=True")
}
Step "4. A second start changes nothing (no new cluster, no re-migration)" {
    $r = Cli @("up")
    ($r.Code -eq 0) -and ($r.Text -match "new cluster: False") -and ($r.Text -match "role/db created: False") -and ($r.Text -match "migrated now: False")
}
Step "5. Backup, verify, restore drill (restore next to the live DB, compare, drop)" {
    $a = Cli @("backup")
    $f = LatestBackup
    $b = Cli @("verify", $f)
    $c = Cli @("drill")
    ($a.Code -eq 0) -and ($b.Code -eq 0) -and ($c.Code -eq 0) -and ($c.Text -match "schema compared with the live database: True")
}
Step "6. Stop then start keeps the data; no second initdb" {
    $m = Marker "add" "before-restart"
    $s = Cli @("stop")
    $u = Cli @("up")
    $k = Marker "check" "before-restart"
    $m -and ($s.Code -eq 0) -and ($u.Code -eq 0) -and ($u.Text -match "new cluster: False") -and $k
}
Step "7. Hard kill of PostgreSQL (Stop-Process -Force on the postmaster), then recovery" {
    $null = Marker "add" "before-kill"
    $pid1 = PostmasterPid
    Write-Host "    killing postmaster pid $pid1"
    Stop-Process -Id $pid1 -Force
    Start-Sleep -Seconds 3
    $st = Cli @("status")
    $r = Cli @("start")
    if ($r.Code -ne 0) { Write-Host "    first start after the kill failed; waiting 10 s and trying once more (note this in your report)"; Start-Sleep -Seconds 10; $r = Cli @("start") }
    $k = Marker "check" "before-kill"
    ($r.Code -eq 0) -and $k
}
Step "8. Hard kill of the application only: the database stays up, a new app start works" {
    $first = Start-App
    $appPid = $script:AppProc.Id
    Write-Host "    killing the application, pid $appPid"
    Stop-Process -Id $appPid -Force
    $script:AppProc = $null
    Start-Sleep -Seconds 2
    $st = Cli @("status")
    $again = Start-App
    $h = Http "/healthz"
    Stop-App
    $first -and ($st.Text -match "ready=True") -and $again -and ($h.Code -eq 200)
}
Step "9. The real application engine survives two PostgreSQL restarts (S2b-8)" {
    $flag = Join-Path $env:TEMP "medverse-dev-probe"
    if (Test-Path $flag) { Remove-Item -Recurse -Force $flag }
    New-Item -ItemType Directory -Path $flag | Out-Null
    $probe = Start-Process -FilePath $Python -ArgumentList @("scripts\dev_engine_probe.py", $flag) -WorkingDirectory $Backend -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $flag "out.txt") -RedirectStandardError (Join-Path $flag "err.txt")
    for ($i = 0; $i -lt 120 -and -not (Test-Path (Join-Path $flag "A_ready")); $i++) { Start-Sleep -Milliseconds 500 }
    $r1 = Cli @("restart"); New-Item -ItemType File -Path (Join-Path $flag "A_go") | Out-Null
    for ($i = 0; $i -lt 120 -and -not (Test-Path (Join-Path $flag "B_ready")); $i++) { Start-Sleep -Milliseconds 500 }
    $r2 = Cli @("restart"); New-Item -ItemType File -Path (Join-Path $flag "B_go") | Out-Null
    $null = $probe.WaitForExit(120000)
    $out = Get-Content (Join-Path $flag "out.txt") -Raw
    Write-Host $out
    ($r1.Code -eq 0) -and ($r2.Code -eq 0) -and ($out -match "A_OK") -and ($out -match "B_OK the open transaction failed as expected") -and ($out -match "B_OK the next request works") -and ($out -notmatch "UNEXPECTED")
}
Step "10. Restore into a NEW database leaves the live data alone" {
    $null = Marker "add" "in-backup"
    $b = Cli @("backup")
    $f = LatestBackup
    $null = Marker "add" "after-backup"
    $r = Cli @("restore", "--file", $f, "--into", "medverse_restore_ps")
    $inCopy = Marker "check" "in-backup" "medverse_restore_ps"
    $lateInCopy = Marker "check" "after-backup" "medverse_restore_ps"       # must be MISSING (exit code 1)
    $liveStill = Marker "check" "after-backup"
    $d = Cli @("drop-db", "medverse_restore_ps")
    ($r.Code -eq 0) -and $inCopy -and (-not $lateInCopy) -and $liveStill -and ($d.Code -eq 0)
}
Step "11. Replace the live data from the backup (application stopped): safety backup + old data kept" {
    $f = LatestBackup
    $r = Cli @("restore", "--file", $f, "--replace-live", "--yes")
    $gone = -not (Marker "check" "after-backup")
    $kept = Marker "check" "in-backup"
    $dbs = Cli @("dbs")
    $old = [regex]::Match($dbs.Text, "medverse_before_restore_\d+_\d+").Value
    $oldHas = if ($old) { Marker "check" "after-backup" $old } else { $false }
    if ($old) { $null = Cli @("drop-db", $old) }
    ($r.Code -eq 0) -and ($r.Text -match "Safety backup") -and $gone -and $kept -and $oldHas
}
if ($WithAcl) {
    Step "12. Folder permissions (icacls) - needs an elevated PowerShell" {
        if (-not $IsAdmin) { Write-Host "    skipped: this PowerShell is not elevated"; return $false }
        $a = Cli @("acl", "--grant-current-user")
        $s = Cli @("acl-show")
        Write-Host "    >>> Look at the lists above: only SYSTEM, Administrators and your own user may appear. 'Users' / 'Everyone' must NOT."
        $up = Cli @("start")        # the database must still start after the lock-down
        ($a.Code -eq 0) -and ($s.Code -eq 0) -and ($up.Code -eq 0)
    }
}
if ($RunPytest) {
    Step "13. backend\tests\test_desktop_pg_real.py against this PostgreSQL" {
        $env:MEDVERSE_TEST_PG_BIN = $PgBin
        & $Python -m pytest tests\test_desktop_pg_real.py -q -p no:cacheprovider 2>&1 | ForEach-Object { Write-Host "    $_" }
        ($LASTEXITCODE -eq 0)
    }
}

Cli @("stop") | Out-Null
Stop-App
Write-Host "`n================ SUMMARY ================"
$script:Results | Format-Table -AutoSize | Out-String | Write-Host
$failed = @($script:Results | Where-Object { $_.Result -eq "FAIL" }).Count
Write-Host "Failed steps: $failed.  Full report (no passwords in it): $Report"
Write-Host "Bring back: the whole text of that report file, plus the folder listing:  dir '$WorkDir\logs' -Recurse | select FullName,Length"
Stop-Transcript | Out-Null
exit $(if ($failed -eq 0) { 0 } else { 1 })
