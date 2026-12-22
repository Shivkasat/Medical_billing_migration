<# Runs ONLY the generated, clearly labelled QA installer on fresh unique roots.
Requires administrator elevation. The installed Medverse shop is never used. #>
param([Parameter(Mandatory=$true)][string]$FixturePath)
$ErrorActionPreference='Stop'
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'This isolated installer drill requires administrator elevation.' }
$fixture = Get-Content -LiteralPath $FixturePath -Raw | ConvertFrom-Json
if (-not $fixture.qa_only -or $fixture.tag -notmatch '^MedverseInstallerQA[0-9a-f]{12}$') { throw 'Not an approved isolated QA fixture.' }
$appDir = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) $fixture.tag
$dataDir = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) $fixture.tag
if ([IO.Path]::GetFullPath($fixture.app_dir) -ine $appDir -or [IO.Path]::GetFullPath($fixture.home) -ine $dataDir) { throw 'Fixture installation roots are not isolated.' }
if ((Test-Path -LiteralPath $appDir) -or (Test-Path -LiteralPath $dataDir) -or (Get-Service -Name $fixture.tag -ErrorAction SilentlyContinue)) { throw 'Fixture roots/service must be fresh.' }
if ((Get-FileHash -LiteralPath $fixture.setup -Algorithm SHA256).Hash -ine $fixture.setup_sha256) { throw 'QA installer changed after compilation.' }
if ([IO.Path]::GetFileName($fixture.setup) -cne 'Medverse_QA_Setup.exe') { throw 'Only the clearly labelled QA setup may run in this drill.' }
$work = [IO.Path]::GetFullPath($fixture.work)
$report = [ordered]@{ok=$false;qa_only=$true;tag=$fixture.tag;app=$appDir;home=$dataDir;checks=@();steps=@();service_removed=$false}
function Run-Installer([string]$Label,[string[]]$Arguments) {
    $log = Join-Path $work ($Label+'.log')
    $process = Start-Process -FilePath $fixture.setup -ArgumentList (@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="'+$appDir+'"'),('/LOG="'+$log+'"'),'/TASKS=""') + $Arguments) -PassThru -Wait -WindowStyle Hidden
    $report.steps += @{step=$Label;exit_code=$process.ExitCode;log=$log}
    if ($process.ExitCode -ne 0) { throw "Isolated installer $Label failed with exit $($process.ExitCode)." }
}
function Uninstall-QA([string]$Label) {
    $uninstaller = Join-Path $appDir 'uninstall\unins000.exe'
    if (-not (Test-Path -LiteralPath $uninstaller)) { throw 'QA uninstaller missing.' }
    $log = Join-Path $work ($Label+'.log')
    $process = Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/LOG="'+$log+'"')) -PassThru -Wait -WindowStyle Hidden
    $report.steps += @{step=$Label;exit_code=$process.ExitCode;log=$log}
    if ($process.ExitCode -ne 0) { throw 'QA uninstall failed.' }
    $deadline=(Get-Date).AddSeconds(20)
    while ((Get-Service -Name $fixture.tag -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 250 }
}
function Check-Health {
    $health=Invoke-RestMethod -Uri ("http://127.0.0.1:"+$fixture.app_port+'/healthz') -TimeoutSec 8
    if ($health.status -ne 'ok' -or $health.version -ne $fixture.version -or $health.mode -ne 'single' -or $health.database.status -ne 'ok') { throw 'QA installer did not start the expected fresh service.' }
}
function Cluster-Identity {
    $output=& (Join-Path $appDir 'pgsql\bin\pg_controldata.exe') '-D' (Join-Path $dataDir 'data\pgdata')
    if ($LASTEXITCODE) { throw 'Cannot inspect QA PostgreSQL cluster identity.' }
    $identity=@($output | Select-String '^Database system identifier:')
    if ($identity.Count -ne 1) { throw 'Missing QA PostgreSQL cluster identity.' }
    return $identity[0].Line.Trim()
}
try {
    New-Item -ItemType Directory -Path (Join-Path $dataDir 'config') | Out-Null
    & icacls.exe $dataDir '/inheritance:r' '/grant:r' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' '*S-1-5-11:RX' | Out-Null
    if ($LASTEXITCODE) { throw 'Cannot protect isolated QA root.' }
    & icacls.exe (Join-Path $dataDir 'config') '/inheritance:r' '/grant:r' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' | Out-Null
    if ($LASTEXITCODE) { throw 'Cannot protect isolated QA config.' }
    "APP_ENV=production`nMEDVERSE_PORT=$($fixture.app_port)`nMEDVERSE_PG_PORT=$($fixture.pg_port)`nMEDVERSE_LICENSE_SERVER_URL=https://mediverese-licence.mediverese-licence-worker.workers.dev`nMEDVERSE_DISCOVERY=0`nMEDVERSE_LICENSE_BACKGROUND=0" | Set-Content -LiteralPath (Join-Path $dataDir 'config\medverse.env') -Encoding ASCII
    Run-Installer 'fresh' @('/MODE=single')
    Check-Health
    $originalKey = (Get-FileHash -LiteralPath (Join-Path $dataDir 'config\secret.key')).Hash
    $originalCluster=Cluster-Identity
    $report.checks+='fresh Inno installation starts bundled PostgreSQL and expected production service'
    $obsolete=Join-Path $appDir 'service\frontend\assets\QAOld-aaaaaaaa.js'
    'obsolete QA asset' | Set-Content -LiteralPath $obsolete -Encoding ASCII
    Run-Installer 'upgrade' @('/UPGRADE')
    Check-Health
    if ((Test-Path -LiteralPath $obsolete) -or (Get-FileHash -LiteralPath (Join-Path $dataDir 'config\secret.key')).Hash -ne $originalKey -or (Cluster-Identity) -ne $originalCluster) { throw 'Upgrade changed the retained database/key or failed to prune the obsolete asset.' }
    $report.checks+='retained-data upgrade preserves cluster identity and session key; old hashed frontend asset removed'
    Uninstall-QA 'uninstall-retain'
    if (-not (Test-Path -LiteralPath (Join-Path $dataDir 'config\secret.key')) -or (Get-Service -Name $fixture.tag -ErrorAction SilentlyContinue)) { throw 'Uninstall did not retain QA data/remove QA service.' }
    Run-Installer 'reinstall' @('/MODE=single')
    Check-Health
    if ((Get-FileHash -LiteralPath (Join-Path $dataDir 'config\secret.key')).Hash -ne $originalKey -or (Cluster-Identity) -ne $originalCluster) { throw 'Retained-data reinstall changed database identity or session key.' }
    $report.checks+='uninstall with data retained and reinstall preserve the same database cluster and session key'
    Uninstall-QA 'final-uninstall-retain'
    $report.ok=$true
} catch { $report.error=$_.Exception.Message }
finally {
    try {
        if (Get-Service -Name $fixture.tag -ErrorAction SilentlyContinue) {
            $helper=Join-Path $appDir 'tools\service_setup.ps1'
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $helper -Action uninstall -Home $dataDir -AppDir $appDir -ServiceName $fixture.tag
            if ($LASTEXITCODE) { throw 'QA service cleanup failed.' }
        }
        $report.service_removed=-not [bool](Get-Service -Name $fixture.tag -ErrorAction SilentlyContinue)
    } catch { $report.cleanup_error=$_.Exception.Message; $report.ok=$false }
    $report | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath (Join-Path $work 'roundtrip-report.json') -Encoding UTF8
}
if (-not $report.ok -or -not $report.service_removed) { throw "Isolated installer acceptance failed; inspect $work" }
Write-Output "PASS isolated Inno fresh/upgrade/uninstall/reinstall: $work"
