<#
.SYNOPSIS
  Service / permission steps of Medverse_Setup.exe (local-first step S3c). Called by the installer, can also be run by hand in an
  ADMINISTRATOR PowerShell. WINDOWS: NOT RUN in the assistant's sandbox.

    service_setup.ps1 -Action stop      -Home <ProgramData\Medverse>                      (upgrade / uninstall: stop and wait; PostgreSQL stops with it)
    service_setup.ps1 -Action install   -AppDir <Program Files\Medverse> -Home <...> -Mode single|lan_server|sync
    service_setup.ps1 -Action start     -Home <...>
    service_setup.ps1 -Action uninstall                                                  (removes the service only; data is NOT touched)

  The service runs as NT SERVICE\Medverse (no password, not an administrator). No password, key or licence is passed on any command line.
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet('stop', 'install', 'start', 'uninstall')][string]$Action,
    [string]$AppDir,
    [string]$Home,
    [ValidateSet('single', 'lan_server', 'sync')][string]$Mode = 'single',
    [string]$ServiceName = 'Medverse',
    [int]$Port = 8470
)
$ErrorActionPreference = 'Stop'
$account = 'NT SERVICE\' + $ServiceName

function Fail([string]$m) { Write-Host "ERROR: $m"; exit 1 }
function Get-Svc { Get-Service -Name $ServiceName -ErrorAction SilentlyContinue }
function Run([string]$file, [string[]]$arguments) {
    $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & $file @arguments 2>&1 | Out-String; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $saved }
    if ($out.Trim()) { Write-Host $out.TrimEnd() }
    if ($code -ne 0) { Fail "$file exited with code $code" }
}

switch ($Action) {
    'stop' {
        $s = Get-Svc
        if ($s -and $s.Status -ne 'Stopped') {
            Stop-Service -Name $ServiceName -Force
            $end = (Get-Date).AddSeconds(100)
            while ((Get-Date) -lt $end -and (Get-Svc).Status -ne 'Stopped') { Start-Sleep -Seconds 1 }
            if ((Get-Svc).Status -ne 'Stopped') { Fail 'The Medverse service did not stop within 100 seconds. Nothing was changed.' }
        }
        Write-Host 'OK stopped'
    }
    'install' {
        if (-not $AppDir -or -not $Home) { Fail '-AppDir and -Home are required.' }
        $exe  = Join-Path $AppDir 'service\medverse_service.exe'
        $wsw  = Join-Path $AppDir 'winsw\WinSW-x64.exe'
        $tmpl = Join-Path $AppDir 'tools\medverse-service-installed.xml.template'
        $pg   = Join-Path $AppDir 'pgsql\bin'
        foreach ($f in @($exe, $wsw, $tmpl, (Join-Path $pg 'initdb.exe'))) { if (-not (Test-Path $f)) { Fail "Missing file: $f" } }
        $svcDir = Join-Path $Home 'service'
        New-Item -ItemType Directory -Force -Path $svcDir, (Join-Path $Home 'logs\winsw') | Out-Null
        $wrapper = Join-Path $svcDir ($ServiceName + '.exe')
        $xmlOut  = Join-Path $svcDir ($ServiceName + '.xml')
        if (Get-Svc) {       # upgrade: the registration stays, only the program files and the XML are refreshed
            Write-Host 'The service exists already: keeping its registration.'
        }
        Copy-Item -Force $wsw $wrapper
        Run $exe @('tool', 'service-xml', '--template', $tmpl, '--out', $xmlOut, '--exe', $exe, '--home', $Home, '--mode', $Mode, '--pg-bin', $pg, '--service-name', $ServiceName)
        if (-not (Get-Svc)) {
            Run $wrapper @('install')
            Run 'sc.exe' @('config', $ServiceName, 'obj=', $account)
            Run 'sc.exe' @('failureflag', $ServiceName, '1')
        }
        foreach ($p in @($AppDir)) { Run 'icacls.exe' @($p, '/grant', "${account}:(OI)(CI)RX") }
        Run 'icacls.exe' @((Join-Path $Home 'logs'), '/grant', "${account}:(OI)(CI)M")
        Run 'icacls.exe' @($svcDir, '/inheritance:r', '/grant:r', '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F', "${account}:(OI)(CI)RX")
        Run $exe @('tool', 'acl', '--home', $Home, '--account', $account)
        Write-Host "OK service '$ServiceName' installed (mode $Mode, account $account)"
    }
    'start' {
        if (-not (Get-Svc)) { Fail "The service '$ServiceName' is not installed." }
        Start-Service -Name $ServiceName
        $end = (Get-Date).AddSeconds(120)
        while ((Get-Date) -lt $end) {
            try { $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/healthz" -UseBasicParsing -TimeoutSec 3; Write-Host "OK running: $($r.Content)"; exit 0 } catch { Start-Sleep -Seconds 2 }
        }
        Write-Host 'The service started but /healthz did not answer in 120 seconds (see the logs folder).'
        exit 2
    }
    'uninstall' {
        $s = Get-Svc
        if ($s) {
            if ($s.Status -ne 'Stopped') { Stop-Service -Name $ServiceName -Force; Start-Sleep -Seconds 5 }
            $wrapper = if ($Home) { Join-Path $Home ("service\" + $ServiceName + '.exe') } else { $null }
            if ($wrapper -and (Test-Path $wrapper)) { Run $wrapper @('uninstall') } else { Run 'sc.exe' @('delete', $ServiceName) }
        }
        Write-Host 'OK service removed (shop data not touched)'
    }
}
