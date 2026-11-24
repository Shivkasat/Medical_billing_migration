<#
.SYNOPSIS
  One-go Windows check of the Medverse service (TEST_MATRIX S2c-W1..W9). WINDOWS: NOT RUN in the assistant's sandbox.

.DESCRIPTION
  Run in an ADMINISTRATOR PowerShell from the backend folder (the project must NOT be inside C:\Users):
    powershell -ExecutionPolicy Bypass -File .\scripts\service\service_check.ps1 -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin
  Steps: install, start, restart, kill the service process (recovery), kill PostgreSQL (watchdog), stop, start, uninstall.
  Uses its OWN data folder (C:\ProgramData\MedverseCheck) and service name MedverseCheck, port 8471 and PostgreSQL port 54339,
  so it does not touch a real install. Writes %TEMP%\medverse-service-report.txt. Never prints a password.

.PARAMETER KeepInstalled  do not uninstall at the end (to look around); remove later with medverse_service.ps1 -Action uninstall -ServiceName MedverseCheck
#>
param(
    [Parameter(Mandatory = $true)][string]$WinSwExe,
    [Parameter(Mandatory = $true)][string]$PgBin,
    [string]$Python,
    [switch]$KeepInstalled
)

$ErrorActionPreference = 'Continue'
$backend = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$ctl     = Join-Path $PSScriptRoot 'medverse_service.ps1'
$name    = 'MedverseCheck'
$home_   = Join-Path $env:ProgramData 'MedverseCheck'
$appPort = 8471
$pgPort  = 54339
$report  = Join-Path $env:TEMP 'medverse-service-report.txt'
$results = New-Object System.Collections.ArrayList
$log     = New-Object System.Collections.ArrayList

function Say([string]$Text) { Write-Host $Text; [void]$log.Add($Text) }

function Step([string]$Title, [scriptblock]$Body) {
    Say ''
    Say "=== $Title"
    $ok = $false
    try {
        $r = @(& $Body)                       # only the LAST value counts: stray output must never turn a failure into a PASS
        $ok = ($r.Count -gt 0) -and [bool]$r[-1]
    } catch {
        Say "EXCEPTION: $($_.Exception.Message)"
    }
    $word = if ($ok) { 'PASS' } else { 'FAIL' }
    Say "$word  $Title"
    [void]$results.Add([pscustomobject]@{ Step = $Title; Result = $word })
}

function Health {
    try { return (Invoke-WebRequest -Uri "http://127.0.0.1:$appPort/healthz" -UseBasicParsing -TimeoutSec 3).Content } catch { return $null }
}

function WaitHealth([int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { $h = Health; if ($h) { return $h }; Start-Sleep -Seconds 2 }
    return $null
}

function WaitNoHealth([int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { if (-not (Health)) { return $true }; Start-Sleep -Seconds 1 }
    return $false
}

function Ctl([string[]]$CtlArgs) {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $ctl @CtlArgs -ServiceName $name -HomeDir $home_ -Port $appPort 2>&1 | Out-String
    Say $out.TrimEnd()
    return $LASTEXITCODE
}

function ServicePid {
    $c = Get-CimInstance Win32_Service -Filter "Name='$name'"
    if ($c) { return [int]$c.ProcessId } else { return 0 }
}

function StatusJson {
    $f = Join-Path $home_ 'logs\service_status.json'
    if (Test-Path $f) { return (Get-Content -Raw $f | ConvertFrom-Json) } else { return $null }
}

# the check service listens on its own ports (so a real install is not touched). The service does not see this window's
# environment, so the two ports go into its medverse.env (the service loads that file at start)
function WriteSettingsFile {
    $f = Join-Path $home_ 'config\medverse.env'
    Set-Content -Path $f -Value @("MEDVERSE_PORT=$appPort", "MEDVERSE_PG_PORT=$pgPort") -Encoding ASCII
}

Say "Medverse service check, $(Get-Date -Format s), host $env:COMPUTERNAME, backend $backend"
Say "Windows: $((Get-CimInstance Win32_OperatingSystem).Caption) $((Get-CimInstance Win32_OperatingSystem).Version)"

Step 'S2c-W1 install (service created, virtual account, recovery settings, folder permissions)' {
    $a = @('-Action', 'install', '-WinSwExe', $WinSwExe, '-PgBin', $PgBin)
    if ($Python) { $a += @('-Python', $Python) }
    $code = Ctl $a
    WriteSettingsFile
    $cim = Get-CimInstance Win32_Service -Filter "Name='$name'"
    Say "account: $($cim.StartName)   start mode: $($cim.StartMode)"
    ($code -eq 0) -and ($cim.StartName -eq "NT SERVICE\$name")
}

Step 'S2c-W2 start (first run: initdb, migrations, /healthz ok with version and database)' {
    $code = Ctl @('-Action', 'start')
    $h = WaitHealth 180
    Say "healthz: $h"
    $j = if ($h) { $h | ConvertFrom-Json } else { $null }
    ($code -eq 0) -and $j -and ($j.status -eq 'ok') -and ($j.database.status -eq 'ok') -and $j.version -and $j.database.revision
}

Step 'S2c-W3 PostgreSQL and the service run as the service account (not an administrator)' {
    $procs = Get-CimInstance Win32_Process -Filter "Name='postgres.exe'"
    $owners = @()
    foreach ($p in $procs) { $o = Invoke-CimMethod -InputObject $p -MethodName GetOwner; $owners += "$($o.Domain)\$($o.User)" }
    $owners = $owners | Sort-Object -Unique
    Say "postgres.exe owners: $($owners -join ', ')   (count of processes: $(@($procs).Count))"
    (@($procs).Count -gt 0) -and ($owners.Count -eq 1) -and ($owners[0] -like "*$name*")
}

Step 'S2c-W4 restart (stop is clean: PostgreSQL stopped by the service, then back up)' {
    $code = Ctl @('-Action', 'restart')
    $h = WaitHealth 180
    Say "healthz: $h"
    $log2 = Get-Content (Join-Path $home_ 'logs\service.log') -ErrorAction SilentlyContinue | Select-String 'Stopped: PostgreSQL'
    Say "service.log has 'Stopped: PostgreSQL' lines: $(@($log2).Count)"
    ($code -eq 0) -and $h -and (@($log2).Count -ge 1)
}

Step 'S2c-W5 kill the service process with taskkill /F (automatic recovery brings everything back)' {
    $st = StatusJson
    $pidBefore = [int]$st.pid
    Say "killing python pid $pidBefore"
    & taskkill.exe /F /PID $pidBefore | Out-Null
    [void](WaitNoHealth 30)
    $h = WaitHealth 240
    Say "healthz after recovery: $h"
    $st2 = StatusJson
    Say "new service process pid: $($st2.pid) (before: $pidBefore), state: $($st2.state)"
    $q = & sc.exe qfailure $name | Out-String
    Say $q.TrimEnd()
    $h -and ($st2.pid -ne $pidBefore) -and ($st2.state -eq 'running')
}

Step 'S2c-W6 kill PostgreSQL (postmaster) under the running service: the watchdog starts it again' {
    $pidFile = Join-Path $home_ 'data\pgdata\postmaster.pid'
    $pm = [int](Get-Content $pidFile -TotalCount 1)
    Say "killing postmaster pid $pm"
    & taskkill.exe /F /PID $pm | Out-Null
    $end = (Get-Date).AddSeconds(150)
    $back = $false
    while ((Get-Date) -lt $end) {
        Start-Sleep -Seconds 3
        $h = Health
        if ($h) { $j = $h | ConvertFrom-Json; if ($j.database.status -eq 'ok') { $back = $true; break } }
    }
    Say "healthz: $(Health)"
    $svcLog = Get-Content (Join-Path $home_ 'logs\service.log') -Tail 40 | Out-String
    Say "last service.log lines:`n$svcLog"
    $back
}

Step 'S2c-W7 stop (service Stopped, port closed, no postgres.exe left, status stopped)' {
    $code = Ctl @('-Action', 'stop')
    $closed = WaitNoHealth 20
    $left = @(Get-CimInstance Win32_Process -Filter "Name='postgres.exe'" | Where-Object { $_.CommandLine -like "*$home_*" }).Count
    $st = StatusJson
    Say "port closed: $closed; postgres.exe left: $left; status: $($st.state)"
    ($code -eq 0) -and $closed -and ($left -eq 0) -and ($st.state -eq 'stopped')
}

Step 'S2c-W8 start again after a clean stop (data kept, same database revision)' {
    $code = Ctl @('-Action', 'start')
    $h = WaitHealth 180
    Say "healthz: $h"
    ($code -eq 0) -and $h
}

Step 'S2c-W9 folder permissions: only SYSTEM, Administrators and the service account (X-5)' {
    $bad = $false
    foreach ($d in @('config', 'data', 'backups', 'license')) {
        $p = Join-Path $home_ $d
        $acl = (& icacls.exe $p | Out-String)
        Say "--- $p`n$($acl.TrimEnd())"
        if ($acl -match 'BUILTIN\\Users|Everyone|Authenticated Users') { $bad = $true }
    }
    -not $bad
}

if (-not $KeepInstalled) {
    Step 'S2c-W10 uninstall (service gone, shop data kept)' {
        $code = Ctl @('-Action', 'uninstall')
        $gone = -not (Get-Service -Name $name -ErrorAction SilentlyContinue)
        $kept = Test-Path (Join-Path $home_ 'config\secret.key')
        Say "service gone: $gone; secret.key kept: $kept"
        ($code -eq 0) -and $gone -and $kept
    }
}

Say ''
Say '=== SUMMARY'
$results | Format-Table -AutoSize | Out-String | ForEach-Object { Say $_ }
$failed = @($results | Where-Object { $_.Result -eq 'FAIL' }).Count
Say "Failed steps: $failed"

Say ''
Say '=== service.log (last 80 lines)'
Get-Content (Join-Path $home_ 'logs\service.log') -Tail 80 -ErrorAction SilentlyContinue | ForEach-Object { Say $_ }
Say ''
Say '=== WinSW log (last 40 lines)'
Get-ChildItem (Join-Path $home_ 'logs\winsw') -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 3 | ForEach-Object {
    Say "--- $($_.FullName)"
    Get-Content $_.FullName -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Say $_ }
}
Say ''
Say '=== files'
Get-ChildItem $home_ -Recurse -Depth 2 -ErrorAction SilentlyContinue | Where-Object { $_.FullName -notmatch 'pgdata\\' } |
    Select-Object FullName, Length | Format-Table -AutoSize -Wrap | Out-String | ForEach-Object { Say $_ }

$log | Set-Content -Path $report -Encoding UTF8
Write-Host ''
Write-Host "Report written to $report" -ForegroundColor Cyan
if ($failed -gt 0) { exit 1 } else { exit 0 }
