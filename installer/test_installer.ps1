<#
.SYNOPSIS
  Windows VM test of Medverse_Setup.exe (local-first step S3c): fresh install, install over an existing one (upgrade), uninstall, data kept.
  WINDOWS: NOT RUN in the assistant's sandbox. Run in an ADMINISTRATOR PowerShell on a CLEAN VM (snapshot first). It only uses silent switches.

    .\test_installer.ps1 -Setup C:\temp\Medverse_Setup.exe [-NewSetup C:\temp\Medverse_Setup_newer.exe] [-Mode single] [-Port 8470]
  -NewSetup: a second build with a HIGHER version, for the upgrade check. Without it the same file is run again (still proves "over existing").
  Prints PASS / FAIL per check and a summary; exit code = number of failures. Never prints a password or key.
#>
param(
    [Parameter(Mandatory = $true)][string]$Setup,
    [string]$NewSetup,
    [ValidateSet('single')][string]$Mode = 'single',
    [int]$Port = 8470,
    [string]$LogDir = (Join-Path $env:TEMP 'medverse_setup_test')
)
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$home_ = Join-Path $env:ProgramData 'Medverse'
$app = Join-Path $env:ProgramFiles 'Medverse'
$fail = 0
function Check([string]$name, [bool]$ok, [string]$detail = '') {
    if ($ok) { Write-Host "PASS  $name" -ForegroundColor Green } else { Write-Host "FAIL  $name  $detail" -ForegroundColor Red; $script:fail++ }
}
function Health { try { (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/healthz" -UseBasicParsing -TimeoutSec 3).Content } catch { $null } }
function WaitHealth { $end = (Get-Date).AddSeconds(150); while ((Get-Date) -lt $end) { $h = Health; if ($h) { return $h }; Start-Sleep 3 }; return $null }
function Marker { Get-Content -Raw (Join-Path $home_ 'config\install.json') | ConvertFrom-Json }

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host 'Run as administrator.'; exit 99 }
$cleanMachine = -not (Test-Path $home_) -and -not (Test-Path $app) -and -not (Get-Service Medverse -ErrorAction SilentlyContinue)
Check 'clean machine: no earlier install or retained shop data' $cleanMachine
if (-not $cleanMachine) {
    Write-Host 'STOP: this drill ends with permanent test-data removal. Use a clean disposable VM; existing shop data was not touched.'
    exit 98
}
$sig = Get-AuthenticodeSignature $Setup
Write-Host "Signature of the installer: $($sig.Status)"

# 1 fresh install
$p = Start-Process -FilePath $Setup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=$LogDir\fresh.log", "/MODE=$Mode") -Wait -PassThru
Check 'fresh: setup exit code 0' ($p.ExitCode -eq 0) "exit $($p.ExitCode), see $LogDir\fresh.log"
Check 'fresh: program files in Program Files\Medverse' ((Test-Path "$app\service\medverse_service.exe") -and (Test-Path "$app\launcher\medverse_launcher.exe") -and (Test-Path "$app\pgsql\bin\initdb.exe"))
Check 'fresh: service registered, automatic start' ((Get-Service Medverse -ErrorAction SilentlyContinue) -and ((Get-CimInstance Win32_Service -Filter "Name='Medverse'").StartMode -eq 'Auto'))
Check 'fresh: service account is NT SERVICE\Medverse' ((Get-CimInstance Win32_Service -Filter "Name='Medverse'").StartName -eq 'NT SERVICE\Medverse')
$h = WaitHealth
Check 'fresh: /healthz answers' ($null -ne $h) 'see ProgramData\Medverse\logs'
Check 'fresh: install marker has the mode' ((Marker).mode -eq $Mode)
Check 'fresh: license folder protected (no Users/Everyone entry)' (-not ((& icacls (Join-Path $home_ 'license')) -match 'BUILTIN\\Users|Everyone'))
Check 'fresh: no secret in the setup log' (-not (Select-String -Path "$LogDir\fresh.log" -Pattern 'MVLK-|password|secret' -Quiet))
Check 'fresh: first screen is the activation page (no shop yet)' ($h -and (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/license/status" -UseBasicParsing).Content -match '"has_shop":\s*false')
Write-Host ''
Write-Host 'MANUAL (browser/launcher): open Medverse from the desktop shortcut, activate with a real key, create a bill. Then press Enter here.' -ForegroundColor Cyan
[void](Read-Host)
$before = @{}
foreach ($f in @('license\licence.json', 'config\secret.key', 'config\install.json')) { $fp = Join-Path $home_ $f; if (Test-Path $fp) { $before[$f] = (Get-FileHash $fp -Algorithm SHA256).Hash } }
$dbCount = (Get-ChildItem (Join-Path $home_ 'data') -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count

# 2 install over the existing one = upgrade
$new = if ($NewSetup) { $NewSetup } else { $Setup }
$p = Start-Process -FilePath $new -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/UPGRADE', "/LOG=$LogDir\upgrade.log", '/MODE=lan_client') -Wait -PassThru
Check 'upgrade: setup exit code 0' ($p.ExitCode -eq 0) "see $LogDir\upgrade.log"
Check 'upgrade: mode kept (a wrong /MODE is ignored)' ((Marker).mode -eq $Mode)
Check 'upgrade: licence file still there' (Test-Path (Join-Path $home_ 'license\licence.json'))
Check 'upgrade: secret.key unchanged' ((Get-FileHash (Join-Path $home_ 'config\secret.key') -Algorithm SHA256).Hash -eq $before['config\secret.key'])
Check 'upgrade: database files still there' ((Get-ChildItem (Join-Path $home_ 'data') -Recurse -File | Measure-Object).Count -ge $dbCount)
Check 'upgrade: service running again' ((Get-Service Medverse).Status -eq 'Running')
Check 'upgrade: /healthz answers' ($null -ne (WaitHealth))
Check 'upgrade: no activation asked again' ((Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/license/status" -UseBasicParsing).Content -match '"has_shop":\s*true')
Write-Host 'MANUAL: sign in, the bill from before is still there, billing works. Then press Enter.' -ForegroundColor Cyan
[void](Read-Host)

# 3 uninstall keeps data
$un = Join-Path $app 'uninstall\unins000.exe'
$p = Start-Process -FilePath $un -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=$LogDir\uninstall.log") -Wait -PassThru
Check 'uninstall: exit code 0' ($p.ExitCode -eq 0)
Check 'uninstall: service removed' (-not (Get-Service Medverse -ErrorAction SilentlyContinue))
Check 'uninstall: program files removed' (-not (Test-Path "$app\service\medverse_service.exe"))
Check 'uninstall: DATA KEPT (database, licence, keys, backups folders)' ((Test-Path (Join-Path $home_ 'data')) -and (Test-Path (Join-Path $home_ 'config\secret.key')) -and (Test-Path (Join-Path $home_ 'license')))

# 4 reinstall finds the old data
$p = Start-Process -FilePath $Setup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=$LogDir\reinstall.log", "/MODE=$Mode") -Wait -PassThru
Check 'reinstall after uninstall: exit 0 and the same shop is there (no first-run page)' (($p.ExitCode -eq 0) -and ($null -ne (WaitHealth)) -and ((Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/license/status" -UseBasicParsing).Content -match '"has_shop":\s*true'))

# 5 explicit data removal
$un = Join-Path $app 'uninstall\unins000.exe'
$p = Start-Process -FilePath $un -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/REMOVEDATA=1', "/LOG=$LogDir\uninstall2.log") -Wait -PassThru
Check '/REMOVEDATA=1: data folder deleted' (-not (Test-Path (Join-Path $home_ 'data')))

Write-Host ''
Write-Host "FAILED CHECKS: $fail   (logs in $LogDir)"
exit $fail
