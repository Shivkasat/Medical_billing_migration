<#
.SYNOPSIS
  Build Medverse_Setup.exe (local-first step S3c). WINDOWS: NOT RUN in the assistant's sandbox.

.DESCRIPTION
  Inputs (all built before, none is built here):
    -ServiceDist   Nuitka standalone folder of medverse_service, with the DESKTOP frontend inside as frontend\   (backend\scripts\build_desktop.ps1 -Target service -FrontendDist ...)
    -LauncherDist  Nuitka standalone folder of medverse_launcher                                                (build_desktop.ps1 -Target launcher)
    -PgDist        PostgreSQL 16 folder that contains bin\initdb.exe (the zip binaries from EnterpriseDB)
    -WinSwExe      WinSW-x64.exe (v2.x). Its SHA256 is printed: compare with the release page.
  Output: <OutDir>\Medverse_Setup.exe and <OutDir>\Medverse_Setup.sha256.txt.

  SIGNING: certificate path and password come ONLY from the environment (never from the repo or the command line):
    $env:MEDVERSE_SIGN_PFX       path of the .pfx          $env:MEDVERSE_SIGN_PASSWORD   its password
  Without them the installer is built UNSIGNED and this script says so loudly (Windows SmartScreen will warn customers).
  A raw Nuitka folder is never the download: only Medverse_Setup.exe is.
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [Parameter(Mandatory = $true)][string]$ServiceDist,
    [Parameter(Mandatory = $true)][string]$LauncherDist,
    [Parameter(Mandatory = $true)][string]$PgDist,
    [Parameter(Mandatory = $true)][string]$WinSwExe,
    [string]$OutDir,
    [string]$InnoCompiler,
    [string]$SignTool,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $OutDir) { $OutDir = Join-Path $PSScriptRoot 'Output' }
function Fail([string]$m) { Write-Host "STOP: $m" -ForegroundColor Red; exit 1 }

if ($env:OS -ne 'Windows_NT') { Fail 'This script is for Windows.' }
if ($Version -notmatch '^[0-9A-Za-z][0-9A-Za-z._+-]{0,39}$') { Fail "Version '$Version' is not valid." }
foreach ($pair in @(@('ServiceDist', "$ServiceDist\medverse_service.exe"), @('ServiceDist frontend', "$ServiceDist\frontend\index.html"),
                    @('LauncherDist', "$LauncherDist\medverse_launcher.exe"), @('PgDist', "$PgDist\bin\initdb.exe"), @('WinSwExe', $WinSwExe))) {
    if (-not (Test-Path $pair[1])) { Fail "$($pair[0]): not found: $($pair[1])" }
}
Write-Host "WinSW SHA256 (compare with the release page): $((Get-FileHash $WinSwExe -Algorithm SHA256).Hash)"

# the release check must pass on BOTH folders (no Super Admin / Sales Exec / storefront code, no secrets) before anything is packed
$py = (Get-Command python -ErrorAction SilentlyContinue)
if ($py) {
    Push-Location (Join-Path $repo 'backend')
    try {
        & python -m scripts.desktop_build check $ServiceDist --role service; if ($LASTEXITCODE -ne 0) { Fail 'Release check of the service folder failed.' }
        & python -m scripts.desktop_build check $LauncherDist --role launcher; if ($LASTEXITCODE -ne 0) { Fail 'Release check of the launcher folder failed.' }
    } finally { Pop-Location }
} else { Write-Host 'WARNING: python not found, release check skipped. Do not ship this build.' -ForegroundColor Yellow }

if (-not $InnoCompiler) {
    foreach ($c in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) { if (Test-Path $c) { $InnoCompiler = $c; break } }
}
if (-not $InnoCompiler -or -not (Test-Path $InnoCompiler)) { Fail 'Inno Setup 6 (ISCC.exe) not found. Install it (free, jrsoftware.org) or pass -InnoCompiler.' }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
& $InnoCompiler "/DAppVersion=$Version" "/DServiceDist=$ServiceDist" "/DLauncherDist=$LauncherDist" "/DPgDist=$PgDist" "/DWinSwExe=$WinSwExe" "/DRepoRoot=$repo" "/DOutDir=$OutDir" (Join-Path $PSScriptRoot 'medverse.iss')
if ($LASTEXITCODE -ne 0) { Fail 'The Inno Setup compiler reported errors (see above).' }
$exe = Join-Path $OutDir 'Medverse_Setup.exe'
if (-not (Test-Path $exe)) { Fail 'Medverse_Setup.exe was not produced.' }

# signing (certificate from the environment only)
if ($env:MEDVERSE_SIGN_PFX -and $env:MEDVERSE_SIGN_PASSWORD) {
    if (-not $SignTool) {
        $SignTool = (Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1).FullName
    }
    if (-not $SignTool) { Fail 'signtool.exe not found (Windows SDK). Pass -SignTool.' }
    & $SignTool sign /fd SHA256 /f $env:MEDVERSE_SIGN_PFX /p $env:MEDVERSE_SIGN_PASSWORD /tr $TimestampUrl /td SHA256 $exe
    if ($LASTEXITCODE -ne 0) { Fail 'Signing failed. The unsigned file must not be shipped.' }
    & $SignTool verify /pa $exe
    if ($LASTEXITCODE -ne 0) { Fail 'The signature does not verify.' }
    Write-Host 'Signed.' -ForegroundColor Green
} else {
    Write-Host ''
    Write-Host '################################################################' -ForegroundColor Yellow
    Write-Host '#  UNSIGNED BUILD: no MEDVERSE_SIGN_PFX / MEDVERSE_SIGN_PASSWORD  #' -ForegroundColor Yellow
    Write-Host '#  Windows SmartScreen will warn. Test use only.                  #' -ForegroundColor Yellow
    Write-Host '################################################################' -ForegroundColor Yellow
}
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
Set-Content -Path (Join-Path $OutDir 'Medverse_Setup.sha256.txt') -Value "$hash  Medverse_Setup.exe" -Encoding ASCII
Write-Host ("OK {0}  {1:N1} MB  SHA256 {2}" -f $exe, ((Get-Item $exe).Length / 1MB), $hash) -ForegroundColor Green
