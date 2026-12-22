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
    [Parameter(Mandatory=$true)][string]$ReportPath,
    [ValidateSet('single','lan_server','sync')][string]$Mode='single',
    [switch]$GuiHandshake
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
$report = [ordered]@{ ok=$false; service=$tag; app=$qaApp; home=$qaHome; version=$Version; mode=$Mode; checks=@(); steps=@(); service_removed=$false }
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
    Invoke-Checked 'powershell.exe' @('-NoProfile','-ExecutionPolicy','Bypass','-File',$helper,'-Action',$Action,'-AppDir',$qaApp,'-Home',$qaHome,'-ServiceName',$tag,'-Mode',$Mode,'-Port',"$appPort")
}
function Check-Health {
    if ($Mode -eq 'lan_server') {
        $healthJson = & $qaPython -c 'import httpx,sys; print(httpx.get(sys.argv[1],verify=sys.argv[2],timeout=5).text)' "https://127.0.0.1:$appPort/healthz" (Join-Path $qaHome 'config\tls\ca.pem')
        if ($LASTEXITCODE) { throw 'LAN health failed with local CA verification enabled.' }
        $health = $healthJson | ConvertFrom-Json
    } else { $health = Invoke-RestMethod "http://127.0.0.1:$appPort/healthz" -TimeoutSec 5 }
    if ($health.status -ne 'ok' -or $health.mode -ne $Mode -or $health.version -ne $Version) { throw 'Unexpected candidate health response.' }
    if ($health.database.status -ne 'ok' -or $health.database.revision -ne $expectedRevision) { throw 'Candidate database did not reach the shipped migration head.' }
}
function Check-Route([string]$Path,[int]$Expected) {
    if ($Mode -eq 'lan_server') {
        $status = & $qaPython -c 'import httpx,sys; print(httpx.get(sys.argv[1],verify=sys.argv[2],timeout=5,follow_redirects=False).status_code)' "https://127.0.0.1:$appPort$Path" (Join-Path $qaHome 'config\tls\ca.pem')
        if ($LASTEXITCODE -ne 0 -or [int]$status -ne $Expected) { throw "Unexpected verified LAN route status: $Path" }
        return
    }
    $request = [Net.HttpWebRequest]::Create("http://127.0.0.1:$appPort$Path")
    $request.AllowAutoRedirect = $false
    $request.Timeout = 5000
    $response = $null
    try {
        try { $response = $request.GetResponse() }
        catch [Net.WebException] {
            $response = $_.Exception.Response
            if ($null -eq $response) { throw }
        }
        if ([int]$response.StatusCode -ne $Expected) { throw "Unexpected desktop route status for $Path : $([int]$response.StatusCode), expected $Expected" }
    } finally { if ($null -ne $response) { $response.Close() } }
}
function Expect-Integrity-Rejection {
    $savedPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $output = & $exe tool verify-release 2>&1 | Out-String; $code=$LASTEXITCODE }
    finally { $ErrorActionPreference=$savedPreference }
    if ($code -ne 1 -or $output -notmatch 'REFUSED:') { throw 'Modified QA installation was not refused by the compiled verifier.' }
}
try {
    $candidate = Join-Path $DistRoot 'service\medverse_service.exe'
    foreach ($required in @($candidate,(Join-Path $PgRoot 'bin\initdb.exe'),'C:\Tools\WinSW-x64.exe',$helper)) {
        if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Missing QA prerequisite: $required" }
    }
    $qaPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
    Push-Location (Join-Path $repoRoot 'backend')
    try {
        $expectedRevision = & $qaPython -c 'import sys; from pathlib import Path; from scripts.desktop_build.smoke import alembic_head; print(alembic_head(Path(sys.argv[1])))' (Join-Path $DistRoot 'service\alembic\versions')
        if ($LASTEXITCODE -ne 0 -or -not $expectedRevision) { throw 'Cannot determine the shipped migration head.' }
        $expectedRevision = "$expectedRevision".Trim()
    } finally { Pop-Location }
    $report.expected_revision = $expectedRevision
    if ((Test-Path -LiteralPath $qaApp) -or (Test-Path -LiteralPath $qaHome) -or (Get-Service $tag -ErrorAction SilentlyContinue)) { throw 'QA destination must be fresh.' }
    New-Item -ItemType Directory -Path $qaApp | Out-Null
    Copy-Item -LiteralPath (Join-Path $DistRoot 'service') -Destination (Join-Path $qaApp 'service') -Recurse
    if (Test-Path -LiteralPath (Join-Path $DistRoot 'launcher\medverse_launcher.exe')) {
        Copy-Item -LiteralPath (Join-Path $DistRoot 'launcher') -Destination (Join-Path $qaApp 'launcher') -Recurse
    }
    Copy-Item -LiteralPath $PgRoot -Destination (Join-Path $qaApp 'pgsql') -Recurse
    New-Item -ItemType Directory -Path (Join-Path $qaApp 'winsw'),(Join-Path $qaApp 'tools') | Out-Null
    Copy-Item -LiteralPath 'C:\Tools\WinSW-x64.exe' -Destination (Join-Path $qaApp 'winsw\WinSW-x64.exe')
    Copy-Item -LiteralPath (Join-Path $repoRoot 'backend\scripts\service\medverse-service-installed.xml.template') -Destination (Join-Path $qaApp 'tools\medverse-service-installed.xml.template')
    Copy-Item -LiteralPath (Join-Path $repoRoot 'installer\service_setup.ps1') -Destination (Join-Path $qaApp 'tools\service_setup.ps1')
    Copy-Item -LiteralPath (Join-Path $repoRoot 'installer\trust_lan_certificate.ps1') -Destination (Join-Path $qaApp 'tools\trust_lan_certificate.ps1')
    $exe = Join-Path $qaApp 'service\medverse_service.exe'
    $report.service_sha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $appPort = Available-Port
    $pgPort = Available-Port
    while ($pgPort -eq $appPort) { $pgPort = Available-Port }
    Invoke-Checked $exe @('tool','secure-execution','--home',$qaHome)
    $configureArgs = @('tool','configure','--home',$qaHome,'--mode',$Mode,'--version',$Version,'--pg-bin',(Join-Path $qaApp 'pgsql\bin'))
    if ($Mode -eq 'sync') { $configureArgs += @('--device-name','QA Counter') }
    Invoke-Checked $exe $configureArgs
    if ($Mode -eq 'lan_server') { Invoke-Checked $exe @('tool','lan-cert','ensure','--home',$qaHome) }
    Add-Content -LiteralPath (Join-Path $qaHome 'config\medverse.env') -Value "`nMEDVERSE_PORT=$appPort`nMEDVERSE_PG_PORT=$pgPort`nMEDVERSE_DISCOVERY=0`nMEDVERSE_LICENSE_BACKGROUND=0" -Encoding UTF8
    Service-Action 'install'
    $registration = Get-CimInstance Win32_Service -Filter "Name='$tag'"
    if ($registration.StartName -ne "NT SERVICE\$tag") { throw 'Incorrect virtual service account.' }
    $report.checks += 'registered unique virtual service account'
    if ([version]$Version -ge [version]'1.0.12') {
        # Separate QA folders only; never point backup tests at the real shop.
        $qaExternal = Join-Path $env:ProgramData ($tag + 'External')
        $qaKeys = Join-Path $env:ProgramData ($tag + 'Keys')
        if ((Test-Path -LiteralPath $qaExternal) -or (Test-Path -LiteralPath $qaKeys)) { throw 'QA destinations must be fresh.' }
        New-Item -ItemType Directory -Path $qaExternal,$qaKeys | Out-Null
        Invoke-Checked 'icacls.exe' @($qaExternal,'/grant',("NT SERVICE\"+$tag+':(OI)(CI)M'))
        Invoke-Checked 'icacls.exe' @($qaKeys,'/inheritance:r','/grant:r','*S-1-5-32-544:(OI)(CI)F','*S-1-5-18:(OI)(CI)F')
        $env:MEDVERSE_HOME = $qaHome
        $env:MEDVERSE_PG_BIN = Join-Path $qaApp 'pgsql\bin'
        $env:DEPLOY_MODE = $Mode
        $env:PYTHONDONTWRITEBYTECODE = '1'
        Invoke-Checked $exe @('db','backup-config','--external-directory',$qaExternal,'--recovery-key-out',(Join-Path $qaKeys 'recovery-key.txt'))
    }
    $startupTimer = [Diagnostics.Stopwatch]::StartNew()
    Service-Action 'start'
    Check-Health
    $startupTimer.Stop()
    $report.first_startup_seconds = [Math]::Round($startupTimer.Elapsed.TotalSeconds,2)
    $report.checks += 'frozen production service started under virtual account'
    foreach ($cloudPath in @('/api/superadmin/clients','/api/sales-exec/me','/api/storefront/admin/settings','/api/storefront/public/shop','/api/auth/support-handoff/abc')) {
        Check-Route $cloudPath 404
    }
    Check-Route '/api/auth/me' 403
    $report.checks += 'shipped migration head reached; cloud-only routes absent and shop authentication enforced'
    if ($GuiHandshake -and (Test-Path -LiteralPath (Join-Path $qaApp 'launcher\.medverse-files.json'))) {
        $readyPath = $ReportPath + '.ready.json'
        $guiResult = $ReportPath + '.gui-result.json'
        @{app=$qaApp;home=$qaHome;server_url="http://127.0.0.1:$appPort";result_path=$guiResult} | ConvertTo-Json | Set-Content -LiteralPath $readyPath -Encoding UTF8
        $guiDeadline = (Get-Date).AddMinutes(5)
        while (-not (Test-Path -LiteralPath $guiResult) -and (Get-Date) -lt $guiDeadline) { Start-Sleep -Seconds 1 }
        if (-not (Test-Path -LiteralPath $guiResult)) { throw "Normal-user GUI acceptance did not report before its deadline. Ready: $readyPath" }
        $gui = Get-Content -LiteralPath $guiResult -Raw | ConvertFrom-Json
        if (-not $gui.ok) { throw 'Normal-user native GUI acceptance failed; see its report.' }
        $report.gui_report=$gui.report
        $report.checks += 'normal-user protected launcher rendered, minimized, restored and reopened without touching installed shop'
    }
    if ([version]$Version -ge [version]'1.0.12') {
        $deadline = (Get-Date).AddSeconds(150)
        $backupVerified = $false
        while ((Get-Date) -lt $deadline) {
            $localPath = Join-Path $qaHome 'data\run\backup-status.json'
            $externalPath = Join-Path $qaHome 'data\run\backup-jobs\external-state.json'
            if ((Test-Path -LiteralPath $localPath) -and (Test-Path -LiteralPath $externalPath)) {
                $local = Get-Content -LiteralPath $localPath -Raw | ConvertFrom-Json
                $external = Get-Content -LiteralPath $externalPath -Raw | ConvertFrom-Json
                if ($local.state -eq 'succeeded' -and $external.state -eq 'verified') {
                    $dump = Join-Path $qaHome ('backups\' + $local.backup)
                    $manifest = Get-Content -LiteralPath ([IO.Path]::ChangeExtension($dump,'.json')) -Raw | ConvertFrom-Json
                    $bundle = [IO.Path]::ChangeExtension($dump,'.mvrecovery')
                    $copied = Join-Path $qaExternal ([IO.Path]::GetFileName($bundle))
                    if (-not $manifest.inventory.tables -or $external.file -ne [IO.Path]::GetFileName($bundle)) { throw 'QA recovery inventory/copy mismatch.' }
                    if ((Get-FileHash -LiteralPath $bundle).Hash -ne (Get-FileHash -LiteralPath $copied).Hash) { throw 'QA external copy differs from local encrypted bundle.' }
                    $backupVerified = $true
                    break
                }
            }
            Start-Sleep -Seconds 2
        }
        if (-not $backupVerified) { throw 'Virtual-account backup/external-copy acceptance did not complete.' }
        $report.checks += 'scheduled catalog/content backup and encrypted external copy verified under virtual service identity'
    }
    Service-Action 'stop'
    if ((Get-Service $tag).Status -ne 'Stopped') { throw 'Service failed to stop.' }
    $report.checks += 'graceful stop completed'
    $catalog = Join-Path $qaApp 'service\.medverse-files.json'
    if (Test-Path -LiteralPath $catalog) {
        $asset = Join-Path $qaApp 'service\frontend\index.html'
        $originalAsset = [IO.File]::ReadAllBytes($asset)
        try {
            [IO.File]::WriteAllBytes($asset, ($originalAsset + [byte[]]@(10)))
            Expect-Integrity-Rejection
        } finally { [IO.File]::WriteAllBytes($asset,$originalAsset) }
        $unexpected = Join-Path $qaApp 'service\unexpected-qa.dll'
        try {
            [IO.File]::WriteAllBytes($unexpected,[byte[]]@(1,2,3))
            Expect-Integrity-Rejection
        } finally { if (Test-Path -LiteralPath $unexpected) { Remove-Item -LiteralPath $unexpected } }
        Invoke-Checked $exe @('tool','verify-release')
        $report.checks += 'compiled signed verifier rejects changed frontend and unexpected DLL; approved bytes restored and verified'
    }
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
