<#
.SYNOPSIS
  Build Medverse_Setup.exe (local-first step S3c). WINDOWS: NOT RUN in the assistant's sandbox.

.DESCRIPTION
  Inputs (all built before, none is built here):
    -ServiceDist   Nuitka standalone folder of medverse_service, with the DESKTOP frontend inside as frontend\   (backend\scripts\build_desktop.ps1 -Target service -FrontendDist ...)
    -LauncherDist  Nuitka standalone folder of medverse_launcher                                                (build_desktop.ps1 -Target launcher)
    -PgDist        PostgreSQL 16 folder that contains bin\initdb.exe (the zip binaries from EnterpriseDB)
    -WinSwExe      WinSW-x64.exe (v2.x). Its SHA256 is printed: compare with the release page.
    -UpdaterDist   Nuitka standalone folder of medverse_updater (S6c)                                          (build_desktop.ps1 -Target updater)
    -UpdateBaseUrl https://address of the release downloads (the folder that holds channels\ and releases\); written into the customer's updater.json
    -TrustedThumbprints  SHA-1 thumbprint(s) (40 hex characters each) of YOUR code signing certificate, as a list. REQUIRED: an updater that trusts nobody refuses every
                   update, so this script refuses to build without it. Find it: Get-PfxCertificate <file.pfx> | Select Thumbprint.
    -LicenseServerUrl  https:// address of YOUR licence server (customers' app activates against it; written into a new medverse.env by the installer). http is accepted only for 127.0.0.1 / localhost (a test build).
    -UpdateChannel stable (default) | beta: the channel a NEW install follows (an existing updater.json is never changed by an upgrade)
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
    [Parameter(Mandatory = $true)][string]$UpdaterDist,
    [Parameter(Mandatory = $true)][string]$UpdateBaseUrl,
    [Parameter(Mandatory = $true)][string]$LicenseServerUrl,
    [Parameter(Mandatory = $true)][string[]]$TrustedThumbprints,
    [ValidateSet('stable', 'beta')][string]$UpdateChannel = 'stable',
    [string]$OutDir,
    [string]$InnoCompiler,
    [string]$SignTool,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$updateKeysFile = Join-Path $UpdaterDist 'update_public_keys.json'
if (-not (Test-Path -LiteralPath $updateKeysFile -PathType Leaf)) { $updateKeysFile = Join-Path $repo 'release\keys\update_public_keys.json' }
if (-not $OutDir) { $OutDir = Join-Path $PSScriptRoot 'Output' }
function Fail([string]$m) { Write-Host "STOP: $m" -ForegroundColor Red; exit 1 }

if ($env:OS -ne 'Windows_NT') { Fail 'This script is for Windows.' }
if ($Version -notmatch '^[0-9A-Za-z][0-9A-Za-z._+-]{0,39}$') { Fail "Version '$Version' is not valid." }
foreach ($pair in @(@('ServiceDist', "$ServiceDist\medverse_service.exe"), @('ServiceDist frontend', "$ServiceDist\frontend\index.html"),
                    @('LauncherDist', "$LauncherDist\medverse_launcher.exe"), @('UpdaterDist', "$UpdaterDist\medverse_updater.exe"), @('PgDist', "$PgDist\bin\initdb.exe"), @('WinSwExe', $WinSwExe),
                    @('update public key', (Join-Path $repo 'release\keys\update_public_keys.json')))) {
    if (-not (Test-Path -LiteralPath $pair[1] -PathType Leaf)) { Fail "$($pair[0]): file not found: $($pair[1])" }
}
# S6c: the updater must be able to trust something and must know where to look. Same rules as the updater's own `write-config` (checked there again at install time).
$thumbs = @($TrustedThumbprints | ForEach-Object { $_ -split '[;,]' } | ForEach-Object { ($_ -replace '\s', '').ToUpper() } | Where-Object { $_ -ne '' })
if ($thumbs.Count -eq 0) { Fail 'TrustedThumbprints is empty. An updater that trusts nobody would refuse every update. Pass the thumbprint of your code signing certificate.' }
foreach ($t in $thumbs) { if ($t -notmatch '^[0-9A-F]{40}$') { Fail "'$t' is not a certificate thumbprint (40 hexadecimal characters)." } }
if ($UpdateBaseUrl -notmatch '^https://[^/@\s?#]+(/[^\s?#]*)?$') { Fail "UpdateBaseUrl '$UpdateBaseUrl' must be a plain https:// address (no user name, query or spaces)." }
$UpdateBaseUrl = $UpdateBaseUrl.TrimEnd('/')
if ($LicenseServerUrl -notmatch '^(https://[^/@\s?#"]+|http://(127\.0\.0\.1|localhost)(:\d+)?)(/[^\s?#"]*)?$') { Fail "LicenseServerUrl '$LicenseServerUrl' must be https:// (http only for 127.0.0.1 or localhost)." }
$LicenseServerUrl = $LicenseServerUrl.TrimEnd('/')
$keyDoc = Get-Content -Raw -LiteralPath $updateKeysFile | ConvertFrom-Json
if ($keyDoc.environment -eq 'dev') { Write-Host 'WARNING: release\keys\update_public_keys.json is the DEV key. Customers would trust an update key whose private half does not exist. Test builds only.' -ForegroundColor Yellow }
Write-Host "WinSW SHA256 (compare with the release page): $((Get-FileHash $WinSwExe -Algorithm SHA256).Hash)"

# the release check must pass on BOTH folders (no Super Admin / Sales Exec / storefront code, no secrets) before anything is packed
$py = (Get-Command python -ErrorAction SilentlyContinue)
if ($py) {
    Push-Location (Join-Path $repo 'backend')
    try {
        & python -m scripts.desktop_build check $ServiceDist --role service; if ($LASTEXITCODE -ne 0) { Fail 'Release check of the service folder failed.' }
        & python -m scripts.desktop_build check $LauncherDist --role launcher; if ($LASTEXITCODE -ne 0) { Fail 'Release check of the launcher folder failed.' }
        & python -m scripts.desktop_build check $UpdaterDist --role updater; if ($LASTEXITCODE -ne 0) { Fail 'Release check of the updater folder failed.' }
    } finally { Pop-Location }
} else { Write-Host 'WARNING: python not found, release check skipped. Do not ship this build.' -ForegroundColor Yellow }

if (-not $InnoCompiler) {
    $compilerCandidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
        "${env:ProgramFiles(x86)}\Inno Setup 7\ISCC.exe"
        "$env:ProgramFiles\Inno Setup 7\ISCC.exe"
    )
    $InnoCompiler = $compilerCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (-not $InnoCompiler -or -not (Test-Path -LiteralPath $InnoCompiler -PathType Leaf)) { Fail 'Inno Setup 6 or 7 (ISCC.exe) not found. Install Inno Setup or pass -InnoCompiler.' }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
& $InnoCompiler "/DAppVersion=$Version" "/DServiceDist=$ServiceDist" "/DLauncherDist=$LauncherDist" "/DPgDist=$PgDist" "/DWinSwExe=$WinSwExe" "/DUpdaterDist=$UpdaterDist" "/DUpdateKeysFile=$updateKeysFile" "/DUpdateBaseUrl=$UpdateBaseUrl" "/DLicenseServerUrl=$LicenseServerUrl" "/DTrustedThumbprints=$($thumbs -join ';')" "/DUpdateChannel=$UpdateChannel" "/DRepoRoot=$repo" "/DOutDir=$OutDir" (Join-Path $PSScriptRoot 'medverse.iss')
if ($LASTEXITCODE -ne 0) { Fail 'The Inno Setup compiler reported errors (see above).' }
$exe = Join-Path $OutDir 'Medverse_Setup.exe'
if (-not (Test-Path $exe)) { Fail 'Medverse_Setup.exe was not produced.' }

# signing (certificate from the environment only)
if ($env:MEDVERSE_SIGN_PFX -and $env:MEDVERSE_SIGN_PASSWORD) {
    if (-not $SignTool) {
        $SignTool = (Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1).FullName
    }
    if (-not $SignTool) { Fail 'signtool.exe not found (Windows SDK). Pass -SignTool.' }
    $signed = $false
    foreach ($attempt in 1..3) {
        & $SignTool sign /fd SHA256 /f $env:MEDVERSE_SIGN_PFX /p $env:MEDVERSE_SIGN_PASSWORD /tr $TimestampUrl /td SHA256 $exe
        if ($LASTEXITCODE -eq 0) { $signed = $true; break }
        if ($attempt -lt 3) { Write-Host 'Signing/timestamp attempt failed; retrying.'; Start-Sleep -Seconds 2 }
    }
    if (-not $signed) { Fail 'Signing failed. The unsigned file must not be shipped.' }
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
