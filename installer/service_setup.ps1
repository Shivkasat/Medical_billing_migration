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
    [Alias('Home')][string]$ServiceHome,
    [ValidateSet('single', 'lan_server', 'sync')][string]$Mode = 'single',
    [string]$ServiceName = 'Medverse',
    [int]$Port
)
$ErrorActionPreference = 'Stop'
$account = 'NT SERVICE\' + $ServiceName
if (!$PSBoundParameters.ContainsKey('Port')) {
    $Port = if ($Mode -eq 'lan_server') { 8443 } else { 8470 }
}

function Fail([string]$m) { Write-Host "ERROR: $m"; exit 1 }
function Get-Svc { Get-Service -Name $ServiceName -ErrorAction SilentlyContinue }
function Run([string]$file, [string[]]$arguments) {
    $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & $file @arguments 2>&1 | Out-String; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $saved }
    if ($out.Trim()) { Write-Host $out.TrimEnd() }
    if ($code -ne 0) { Fail "$file exited with code $code" }
}

function Stop-Medverse {
    $service = Get-Svc
    if (-not $service -or $service.Status -eq 'Stopped') { return }

    if ($service.Status -ne 'StopPending') {
        $service.Stop()
    }
    if ($AppDir -and $ServiceHome) {
        $exe = Join-Path $AppDir 'service\medverse_service.exe'
        if (Test-Path -LiteralPath $exe -PathType Leaf) {
            $env:MEDVERSE_HOME = $ServiceHome
            Run $exe @('stop', '--timeout', '85')
        }
    }
    $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(15))
}

switch ($Action) {
    'stop' {
        Stop-Medverse
        Write-Host 'OK stopped'
    }
    'install' {
        if (-not $AppDir -or -not $ServiceHome) { Fail '-AppDir and -Home are required.' }
        $exe  = Join-Path $AppDir 'service\medverse_service.exe'
        $wsw  = Join-Path $AppDir 'winsw\WinSW-x64.exe'
        $tmpl = Join-Path $AppDir 'tools\medverse-service-installed.xml.template'
        $pg   = Join-Path $AppDir 'pgsql\bin'
        foreach ($f in @($exe, $wsw, $tmpl, (Join-Path $pg 'initdb.exe'))) { if (-not (Test-Path $f)) { Fail "Missing file: $f" } }
        Run $exe @('tool', 'secure-execution', '--home', $ServiceHome, '--service-account', $account)
        $svcDir = Join-Path $ServiceHome 'service'
        New-Item -ItemType Directory -Force -Path $svcDir, (Join-Path $ServiceHome 'logs\winsw') | Out-Null
        $wrapper = Join-Path $svcDir ($ServiceName + '.exe')
        $xmlOut  = Join-Path $svcDir ($ServiceName + '.xml')
        if (Get-Svc) {       # upgrade: the registration stays, only the program files and the XML are refreshed
            Write-Host 'The service exists already: keeping its registration.'
        }
        Copy-Item -Force $wsw $wrapper
        Run $exe @('tool', 'service-xml', '--template', $tmpl, '--out', $xmlOut, '--exe', $exe, '--home', $ServiceHome, '--mode', $Mode, '--pg-bin', $pg, '--service-name', $ServiceName)
        if (-not (Get-Svc)) {
            Run $wrapper @('install')
            Run (Join-Path $env:SystemRoot 'System32\sc.exe') @('config', $ServiceName, 'obj=', $account)
            Run (Join-Path $env:SystemRoot 'System32\sc.exe') @('failureflag', $ServiceName, '1')
        }
        foreach ($p in @($AppDir)) { Run (Join-Path $env:SystemRoot 'System32\icacls.exe') @($p, '/grant', "${account}:(OI)(CI)RX") }
        Run (Join-Path $env:SystemRoot 'System32\icacls.exe') @((Join-Path $ServiceHome 'logs'), '/grant', "${account}:(OI)(CI)M")
        Run (Join-Path $env:SystemRoot 'System32\icacls.exe') @($svcDir, '/inheritance:r', '/grant:r', '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F', "${account}:(OI)(CI)RX")
        Run $exe @('tool', 'acl', '--home', $ServiceHome, '--account', $account)
        Write-Host "OK service '$ServiceName' installed (mode $Mode, account $account)"
    }
    'start' {
        if (-not (Get-Svc)) { Fail "The service '$ServiceName' is not installed." }
        Start-Service -Name $ServiceName
        $end = (Get-Date).AddSeconds(120)
        while ((Get-Date) -lt $end) {
            try {
                if ($Mode -eq 'lan_server') {
                    # The LAN certificate belongs to the shop. This probe sends no credentials and stays on loopback.
                    $content = & "$env:SystemRoot\System32\curl.exe" --noproxy '*' --insecure --fail --silent --max-time 3 "https://127.0.0.1:$Port/healthz"
                    if ($LASTEXITCODE -ne 0) { throw 'LAN health probe failed.' }
                } else {
                    $content = (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/healthz" -UseBasicParsing -TimeoutSec 3).Content
                }
                $health = $content | ConvertFrom-Json
                if ($health.status -eq 'ok' -and $health.mode -eq $Mode) { Write-Host "OK running: $content"; exit 0 }
            } catch {
                # Retry during database startup and migrations.
            }
            Start-Sleep -Seconds 2
        }
        Write-Host 'The service started but /healthz did not answer in 120 seconds (see the logs folder).'
        exit 2
    }
    'uninstall' {
        $s = Get-Svc
        if ($s) {
            Stop-Medverse
            $wrapper = if ($ServiceHome) { Join-Path $ServiceHome ("service\" + $ServiceName + '.exe') } else { $null }
            if ($wrapper -and (Test-Path $wrapper)) { Run $wrapper @('uninstall') } else { Run (Join-Path $env:SystemRoot 'System32\sc.exe') @('delete', $ServiceName) }
        }
        Write-Host 'OK service removed (shop data not touched)'
    }
}
