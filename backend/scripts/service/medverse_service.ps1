<#
.SYNOPSIS
  Install / remove / control the Medverse Windows service (local-first step S2c). WINDOWS: NOT RUN in the assistant's sandbox.

.DESCRIPTION
  Wrapper: WinSW (https://github.com/winsw/winsw), a single exe renamed to the service name next to an XML file.
  Why WinSW and not NSSM or pywin32: see docs/local-first/DECISIONS.md D2 (S2c addendum).

  Run in an ADMINISTRATOR PowerShell, from the backend folder:
    .\scripts\service\medverse_service.ps1 -Action install   -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin
    .\scripts\service\medverse_service.ps1 -Action start
    .\scripts\service\medverse_service.ps1 -Action status
    .\scripts\service\medverse_service.ps1 -Action restart
    .\scripts\service\medverse_service.ps1 -Action stop
    .\scripts\service\medverse_service.ps1 -Action uninstall        (the shop data is NOT deleted)

  The service runs as the virtual account "NT SERVICE\<ServiceName>" (no password, not an administrator: PostgreSQL
  refuses to run as an administrator). The program folder must NOT be inside C:\Users (that account cannot read it).
  After the service exists, the install step locks config / data / backups / license down with `python -m app.desktop acl`.

.PARAMETER Action       install | uninstall | start | stop | restart | status
.PARAMETER WinSwExe     (install) path of the downloaded WinSW exe (WinSW-x64.exe). Its SHA256 is printed: compare it with the release page.
.PARAMETER PgBin        (install) folder with initdb.exe of PostgreSQL 16
.PARAMETER Python       (install) python.exe that has the backend packages (default: backend\.venv\Scripts\python.exe)
.PARAMETER Mode         (install) single | lan_server | sync   (default single)
.PARAMETER HomeDir      data root (default %ProgramData%\Medverse)
.PARAMETER ServiceName  default Medverse
.PARAMETER Port         port to test /healthz on (default 8470, or MEDVERSE_PORT)
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet('install', 'uninstall', 'start', 'stop', 'restart', 'status')][string]$Action,
    [string]$WinSwExe,
    [string]$PgBin,
    [string]$Python,
    [ValidateSet('single', 'lan_server', 'sync')][string]$Mode = 'single',
    [string]$HomeDir,
    [string]$ServiceName = 'Medverse',
    [int]$Port = 8470
)

$ErrorActionPreference = 'Stop'
$backend = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $HomeDir) { $HomeDir = Join-Path $env:ProgramData 'Medverse' }
$serviceDir = Join-Path $HomeDir 'service'
$serviceExe = Join-Path $serviceDir ($ServiceName + '.exe')
$serviceXml = Join-Path $serviceDir ($ServiceName + '.xml')
$account    = 'NT SERVICE\' + $ServiceName

function Fail([string]$Message) {
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-ServiceOrNull {
    return Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
}

function Escape-Xml([string]$Text) {
    return [Security.SecurityElement]::Escape($Text)
}

function Invoke-Native([string]$File, [string[]]$Arguments) {
    # Run a program, show its output, fail on a non-zero exit code (PowerShell 5.1 safe: stderr is not turned into an error).
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $File @Arguments 2>&1 | Out-String
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($out.Trim()) { Write-Host $out.TrimEnd() }
    if ($code -ne 0) { Fail "$File exited with code $code" }
}

function Get-Health {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/healthz" -UseBasicParsing -TimeoutSec 3
        return $r.Content
    } catch {
        return $null
    }
}

function Wait-Healthy([int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        $h = Get-Health
        if ($h) { return $h }
        Start-Sleep -Seconds 2
    }
    return $null
}

function Wait-ServiceState([string]$State, [int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        $s = Get-ServiceOrNull
        if ($null -eq $s) { return ($State -eq 'Gone') }
        if ($s.Status.ToString() -eq $State) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

if (-not (Test-Admin)) { Fail 'Open PowerShell with "Run as administrator" and run this again.' }

switch ($Action) {

    'install' {
        if (Get-ServiceOrNull) { Fail "The service '$ServiceName' is already installed. Run -Action uninstall first." }
        if (-not $WinSwExe -or -not (Test-Path $WinSwExe)) { Fail 'Give -WinSwExe <path of WinSW-x64.exe> (download it from the WinSW releases page).' }
        if (-not $PgBin -or -not (Test-Path (Join-Path $PgBin 'initdb.exe'))) { Fail 'Give -PgBin <folder that contains initdb.exe> (PostgreSQL 16 binaries).' }
        if (-not $Python) { $Python = Join-Path $backend '.venv\Scripts\python.exe' }
        if (-not (Test-Path $Python)) { Fail "Python not found: $Python. Give -Python <python.exe with the backend packages installed>." }
        if ($backend -like '*\Users\*') {
            Fail "The program folder $backend is inside C:\Users. The service account cannot read it. Copy the project to a folder such as C:\MedverseDev and run from there."
        }
        $Python = (Resolve-Path $Python).Path
        $PgBin  = (Resolve-Path $PgBin).Path
        # the packages must be importable by this python (cheap early check; the real run is as the service account)
        $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $Python -c "import fastapi, uvicorn, psycopg2, alembic" 2>$null
        $importCode = $LASTEXITCODE
        $ErrorActionPreference = $saved
        if ($importCode -ne 0) { Fail "$Python cannot import fastapi / uvicorn / psycopg2 / alembic. Install backend\requirements.txt into it first." }
        $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $basePrefix = (& $Python -c "import sys; print(sys.base_prefix)" 2>$null | Out-String).Trim()
        $ErrorActionPreference = $saved
        if ($basePrefix -like '*\Users\*') {
            Fail "This python belongs to the Windows user ($basePrefix), so the service account cannot run it. Install Python for ALL users (for example C:\Program Files\Python312), create the venv from that, and run again."
        }

        Write-Host "WinSW exe SHA256 (compare with the release page): $((Get-FileHash $WinSwExe -Algorithm SHA256).Hash)"
        foreach ($d in @('config', 'data', 'logs', 'logs\winsw', 'backups', 'license')) {
            New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir $d) | Out-Null
        }
        New-Item -ItemType Directory -Force -Path $serviceDir | Out-Null
        Copy-Item -Force $WinSwExe $serviceExe

        $xml = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'medverse-service.xml.template')
        $values = @{
            '@@SERVICE_NAME@@' = $ServiceName; '@@PYTHON@@' = $Python; '@@BACKEND_DIR@@' = $backend
            '@@DEPLOY_MODE@@' = $Mode; '@@HOME@@' = $HomeDir; '@@PG_BIN@@' = $PgBin
        }
        foreach ($k in $values.Keys) { $xml = $xml.Replace($k, (Escape-Xml $values[$k])) }
        if ($xml -match '@@') { Fail 'The service template still has an unfilled @@ value.' }
        [IO.File]::WriteAllText($serviceXml, $xml, (New-Object Text.UTF8Encoding($false)))

        Write-Host '--- installing the service'
        Invoke-Native $serviceExe @('install')
        Invoke-Native 'sc.exe' @('config', $ServiceName, 'obj=', $account)         # virtual account: no password, not an administrator
        Invoke-Native 'sc.exe' @('failureflag', $ServiceName, '1')                 # recovery also when the process exits with an error code

        Write-Host '--- permissions (the account exists now)'
        foreach ($p in @($backend, $PgBin, (Split-Path -Parent $Python))) {
            Invoke-Native 'icacls.exe' @($p, '/grant', "${account}:(OI)(CI)RX")
        }
        Invoke-Native 'icacls.exe' @((Join-Path $HomeDir 'logs'), '/grant', "${account}:(OI)(CI)M")
        # service folder: only administrators and SYSTEM may change the service program; the account may read it
        Invoke-Native 'icacls.exe' @($serviceDir, '/inheritance:r', '/grant:r', '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F', "${account}:(OI)(CI)RX")
        $env:DEPLOY_MODE = $Mode; $env:MEDVERSE_HOME = $HomeDir; $env:MEDVERSE_PG_BIN = $PgBin
        Push-Location $backend
        try { Invoke-Native $Python @('-m', 'app.desktop', '--pg-bin', $PgBin, 'acl', '--account', $account) } finally { Pop-Location }

        Write-Host '--- recovery settings (check: restart, restart, restart, then nothing)'
        Invoke-Native 'sc.exe' @('qfailure', $ServiceName)
        Write-Host ''
        Write-Host "OK installed '$ServiceName' (mode $Mode, account $account). Start it with: .\scripts\service\medverse_service.ps1 -Action start" -ForegroundColor Green
    }

    'start' {
        if (-not (Get-ServiceOrNull)) { Fail "The service '$ServiceName' is not installed." }
        Start-Service -Name $ServiceName
        $h = Wait-Healthy 120
        if ($h) { Write-Host "OK running. /healthz: $h" -ForegroundColor Green }
        else {
            Write-Host 'The service started but /healthz did not answer in 120 seconds.' -ForegroundColor Yellow
            $st = Join-Path $HomeDir 'logs\service_status.json'
            if (Test-Path $st) { Write-Host (Get-Content -Raw $st) }
            exit 2
        }
    }

    'stop' {
        $s = Get-ServiceOrNull
        if (-not $s) { Fail "The service '$ServiceName' is not installed." }
        if ($s.Status -ne 'Stopped') { Stop-Service -Name $ServiceName -Force }
        if (Wait-ServiceState 'Stopped' 100) { Write-Host 'OK stopped' -ForegroundColor Green } else { Fail 'The service did not stop within 100 seconds.' }
    }

    'restart' {
        & $PSCommandPath -Action stop -ServiceName $ServiceName -HomeDir $HomeDir -Port $Port
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $PSCommandPath -Action start -ServiceName $ServiceName -HomeDir $HomeDir -Port $Port
        exit $LASTEXITCODE
    }

    'status' {
        $s = Get-ServiceOrNull
        if (-not $s) { Write-Host "The service '$ServiceName' is not installed."; exit 1 }
        $cim = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
        Write-Host "Service: $($s.Status), start type: $($cim.StartMode), account: $($cim.StartName), pid: $($cim.ProcessId)"
        $h = Get-Health
        if ($h) { Write-Host "/healthz: $h" } else { Write-Host '/healthz: no answer' }
        $st = Join-Path $HomeDir 'logs\service_status.json'
        if (Test-Path $st) { Write-Host 'service_status.json:'; Write-Host (Get-Content -Raw $st) }
        Write-Host "Logs: $(Join-Path $HomeDir 'logs')  (service.log, winsw\, postgres\)"
    }

    'uninstall' {
        $s = Get-ServiceOrNull
        if ($s) {
            if ($s.Status -ne 'Stopped') { Stop-Service -Name $ServiceName -Force }
            if (-not (Wait-ServiceState 'Stopped' 100)) { Fail 'The service did not stop within 100 seconds; not removing it.' }
            Invoke-Native $serviceExe @('uninstall')
            if (-not (Wait-ServiceState 'Gone' 30)) { Write-Host 'The service is marked for deletion; it disappears after the next restart of Windows or when all service windows are closed.' -ForegroundColor Yellow }
        } else {
            Write-Host "The service '$ServiceName' was not installed."
        }
        Remove-Item -Force -ErrorAction SilentlyContinue $serviceExe, $serviceXml
        Write-Host "OK removed. The shop data in $HomeDir (database, keys, backups, logs) was NOT deleted." -ForegroundColor Green
    }
}
