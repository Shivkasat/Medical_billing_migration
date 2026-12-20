<#
Isolated frozen WinSW acceptance. Requires an Administrator PowerShell.
Creates only a uniquely named MedverseQA service and fresh QA folders. Never
installs the shipping setup on a PC containing a real shop. QA evidence/data is
retained; the temporary service registration is removed in finally.
#>
param(
    [Parameter(Mandatory=$true)][string]$DistRoot,
    [Parameter(Mandatory=$true)][string]$PgRoot,
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$ReportPath
)
$ErrorActionPreference = 'Stop'
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this isolated service check in an Administrator PowerShell.'
}
$repoRoot = Split-Path $PSScriptRoot -Parent
$tag = 'MedverseQA' + [guid]::NewGuid().ToString('N').Substring(0,12)
$qaApp = Join-Path $env:ProgramFiles $tag
$qaHome = Join-Path $env:ProgramData $tag
$helper = Join-Path $repoRoot 'installer\service_setup.ps1'
$report = [ordered]@{ ok=$false; service=$tag; app=$qaApp; home=$qaHome; version=$Version; checks=@(); steps=@(); service_removed=$false }
function Available-Port {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
    $listener.Start()
    try { return $listener.LocalEndpoint.Port } finally { $listener.Stop() }
}
function Invoke-Checked([string]$File,[string[]]$Arguments) {
    $savedPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $output = & $File @Arguments 2>&1 | Out-String; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $savedPreference }
    $report.steps += @{ file=$File; exit_code=$code; output=$output.Trim() }
    if ($code -ne 0) { throw "$File failed with exit ${code}: $($output.Trim())" }
}
function Service-Action([string]$Action) {
    Invoke-Checked 'powershell.exe' @('-NoProfile','-ExecutionPolicy','Bypass','-File',$helper,'-Action',$Action,'-AppDir',$qaApp,'-Home',$qaHome,'-ServiceName',$tag,'-Mode','single','-Port',"$appPort")
}
function Check-Health {
    $health = Invoke-RestMethod "http://127.0.0.1:$appPort/healthz" -TimeoutSec 5
    if ($health.status -ne 'ok' -or $health.mode -ne 'single' -or $health.version -ne $Version) { throw 'Unexpected candidate health response.' }
}
try {
    $candidate = Join-Path $DistRoot 'service\medverse_service.exe'
    foreach ($required in @($candidate,(Join-Path $PgRoot 'bin\initdb.exe'),'C:\Tools\WinSW-x64.exe',$helper)) {
        if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Missing QA prerequisite: $required" }
    }
    if ((Test-Path -LiteralPath $qaApp) -or (Test-Path -LiteralPath $qaHome) -or (Get-Service $tag -ErrorAction SilentlyContinue)) { throw 'QA destination must be fresh.' }
    New-Item -ItemType Directory -Path $qaApp | Out-Null
    Copy-Item -LiteralPath (Join-Path $DistRoot 'service') -Destination (Join-Path $qaApp 'service') -Recurse
    Copy-Item -LiteralPath $PgRoot -Destination (Join-Path $qaApp 'pgsql') -Recurse
    New-Item -ItemType Directory -Path (Join-Path $qaApp 'winsw'),(Join-Path $qaApp 'tools') | Out-Null
    Copy-Item -LiteralPath 'C:\Tools\WinSW-x64.exe' -Destination (Join-Path $qaApp 'winsw\WinSW-x64.exe')
    Copy-Item -LiteralPath (Join-Path $repoRoot 'backend\scripts\service\medverse-service-installed.xml.template') -Destination (Join-Path $qaApp 'tools\medverse-service-installed.xml.template')
    $qaTemplate = Join-Path $qaApp 'tools\medverse-service-installed.xml.template'
    (Get-Content -LiteralPath $qaTemplate -Raw).Replace('<name>Medverse</name>',"<name>$tag</name>") | Set-Content -LiteralPath $qaTemplate -Encoding UTF8
    $exe = Join-Path $qaApp 'service\medverse_service.exe'
    $report.service_sha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $appPort = Available-Port
    $pgPort = Available-Port
    while ($pgPort -eq $appPort) { $pgPort = Available-Port }
    Invoke-Checked $exe @('tool','secure-execution','--home',$qaHome)
    Invoke-Checked $exe @('tool','configure','--home',$qaHome,'--mode','single','--version',$Version,'--pg-bin',(Join-Path $qaApp 'pgsql\bin'))
    Add-Content -LiteralPath (Join-Path $qaHome 'config\medverse.env') -Value "`nMEDVERSE_PORT=$appPort`nMEDVERSE_PG_PORT=$pgPort`nMEDVERSE_DISCOVERY=0`nMEDVERSE_LICENSE_BACKGROUND=0" -Encoding UTF8
    Service-Action 'install'
    $registration = Get-CimInstance Win32_Service -Filter "Name='$tag'"
    if ($registration.StartName -ne "NT SERVICE\$tag") { throw 'Incorrect virtual service account.' }
    $report.checks += 'registered unique virtual service account'
    Service-Action 'start'
    Check-Health
    $report.checks += 'frozen production service started under virtual account'
    Service-Action 'stop'
    if ((Get-Service $tag).Status -ne 'Stopped') { throw 'Service failed to stop.' }
    $report.checks += 'graceful stop completed'
    Service-Action 'install'
    $report.checks += 'service reconfiguration accepts existing runtime logs'
    Service-Action 'start'
    Check-Health
    $report.checks += 'restart healthy with existing database'
    Service-Action 'stop'
    $secretBefore=(Get-FileHash -LiteralPath (Join-Path $qaHome 'config\secret.key')).Hash
    Service-Action 'uninstall'
    $removeDeadline=(Get-Date).AddSeconds(20)
    while((Get-Service $tag -ErrorAction SilentlyContinue) -and (Get-Date) -lt $removeDeadline) { Start-Sleep -Milliseconds 250 }
    if(Get-Service $tag -ErrorAction SilentlyContinue) { throw 'QA service registration is still pending removal.' }
    Service-Action 'install'
    Service-Action 'start'
    Check-Health
    if((Get-FileHash -LiteralPath (Join-Path $qaHome 'config\secret.key')).Hash -ne $secretBefore) { throw 'Retained session key changed on reinstall.' }
    $report.checks += 'uninstall with data retained, reinstall and startup preserve existing key'
    Service-Action 'stop'
    $report.ok = $true
} catch {
    $report.error = $_.Exception.Message
} finally {
    try {
        if (Get-Service $tag -ErrorAction SilentlyContinue) { Service-Action 'uninstall' }
        $report.service_removed = -not [bool](Get-Service $tag -ErrorAction SilentlyContinue)
    } catch { $report.cleanup_error = $_.Exception.Message; $report.ok = $false }
    $parent = Split-Path ([IO.Path]::GetFullPath($ReportPath)) -Parent
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    $report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
}
if (-not $report.ok) { throw "Native service QA failed; see $ReportPath" }
Write-Host "PASS native service QA; evidence: $ReportPath"
