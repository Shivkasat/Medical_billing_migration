param(
    [string]$DistRoot = (Join-Path $PSScriptRoot '../backend/build/dist-cloud-1.0.8'),
    [string]$Version = '1.0.8',
    [string]$SecretsDirectory = 'C:/secrets/medverse-cloud',
    [string]$PublisherThumbprint = '41D7CE849DCAD02F547D9460FF622D3434141A03',
    [string]$WinSw = 'C:/Tools/WinSW-x64.exe',
    [string]$LicenseServerUrl = 'https://mediverese-licence.mediverese-licence-worker.workers.dev',
    [string]$UpdateBaseUrl = 'https://mediverese.pages.dev/downloads',
    [string]$Notes = 'Local pilot for licence activation and owner controls.'
)

$ErrorActionPreference = 'Stop'
$env:MEDVERSE_DESKTOP_LAUNCH_ONLY='1'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$buildRoot = Join-Path $repo 'backend/build'
$pilotDir = Join-Path $env:LOCALAPPDATA 'MedversePilot'
New-Item -ItemType Directory -Path $pilotDir -Force | Out-Null
$python = Join-Path $repo '.venv/Scripts/python.exe'
$dist = (Resolve-Path -LiteralPath $DistRoot).Path
$postgres = Join-Path $buildRoot 'pgsql-pilot-runtime'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$output = Join-Path $buildRoot "pilot-$Version-$stamp"
$work = Join-Path $buildRoot "pilot-packaging-$stamp"

foreach ($component in @('service','launcher','updater')) {
    $exe = Join-Path $dist "$component/medverse_$component.exe"
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Native build output is missing: $exe" }
}

foreach ($entry in @('installer','release/medverse_release','backend/scripts/desktop_build','backend/scripts/service','backend/alembic/versions')) {
    $destination = Join-Path $work $entry
    New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $entry) -Destination $destination -Recurse
}
# Migration smoke tests can create Python bytecode inside the frozen service's
# data folders. Package a clean snapshot, without modifying a running QA build.
# Keep every other file so the release checker still rejects unexpected content.
$cleanDist = Join-Path $work 'native'
foreach ($component in @('service','launcher','updater')) {
    $source = Join-Path $dist $component
    $destination = Join-Path $cleanDist $component
    & robocopy.exe $source $destination /E /XD __pycache__ /XF '*.pyc' '*.pyo' /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Could not stage the $component payload." }
}
$dist = $cleanDist
$registryDirectory = Join-Path $work 'release/keys'
New-Item -ItemType Directory -Path $registryDirectory -Force | Out-Null
$signedRegistry = Join-Path $dist 'updater/update_public_keys.json'
if (-not (Test-Path -LiteralPath $signedRegistry)) { $signedRegistry = Join-Path $SecretsDirectory 'update-public.json' }
Copy-Item -LiteralPath $signedRegistry -Destination (Join-Path $registryDirectory 'update_public_keys.json')
$env:MEDVERSE_UPDATE_PUBLIC_KEYS_FILE = $signedRegistry
# Authenticated components must still match the exact tools/runtime going into
# this installer. Do not re-sign a stale native build to conceal source drift.
if (Test-Path -LiteralPath (Join-Path $dist 'service/.medverse-files.json')) {
    Push-Location (Join-Path $repo 'backend')
    try {
        foreach ($component in @('service','launcher','updater')) {
            $catalogArgs = @('-m','scripts.desktop_build','catalog','--verify','--dist',(Join-Path $dist $component),'--role',$component,'--version',$Version)
            if ($component -eq 'service') { $catalogArgs += @('--pg-root',$postgres,'--winsw',$WinSw) }
            & $python @catalogArgs
            if ($LASTEXITCODE) { throw "Signed $component payload or packaging dependency changed; rebuild the candidate." }
        }
    } finally { Pop-Location }
}

$certificate = Get-Item "Cert:/CurrentUser/My/$PublisherThumbprint"
$pfx = Join-Path $pilotDir ('code-signing-' + [guid]::NewGuid() + '.pfx')
$env:MEDVERSE_SIGN_PFX = $pfx
$env:MEDVERSE_SIGN_PASSWORD = [guid]::NewGuid().ToString('N')
$env:MEDVERSE_UPDATE_SIGNING_KEY_FILE = Join-Path $SecretsDirectory 'update-signing.key'
$env:Path = (Split-Path -Parent $python) + ';' + $env:Path

Push-Location (Join-Path $work 'release')
try {
    $password = ConvertTo-SecureString $env:MEDVERSE_SIGN_PASSWORD -AsPlainText -Force
    Export-PfxCertificate -Cert $certificate -FilePath $pfx -Password $password | Out-Null
    & $python -m medverse_release build --nuitka-done --skip-frontend --version $Version --min-supported 1.0 --channel beta --update-channel beta --kid upd-cloud-1 --notes $Notes --out $output --service-dist (Join-Path $dist 'service') --launcher-dist (Join-Path $dist 'launcher') --updater-dist (Join-Path $dist 'updater') --pg-dist $postgres --winsw $WinSw --update-base-url $UpdateBaseUrl --license-server-url $LicenseServerUrl --trusted-thumbprints $certificate.Thumbprint
    if ($LASTEXITCODE) { throw 'Pilot installer packaging failed.' }
    & $python -m medverse_release verify $output
    if ($LASTEXITCODE) { throw 'Pilot release verification failed.' }
    Write-Output $output
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $pfx -PathType Leaf) { Remove-Item -LiteralPath $pfx }
    Remove-Item Env:MEDVERSE_SIGN_PASSWORD
}
