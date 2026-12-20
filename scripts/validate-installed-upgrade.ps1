<# Upgrade acceptance for an existing shop. Administrator required.
Checks the exact installer hash/publisher, takes and verifies a private backup,
runs the shipping upgrade, and checks health, licence, key and row preservation.
Never deletes/restores shop data or intentionally injects a failed live upgrade.
#>
param(
    [Parameter(Mandatory=$true)][string]$Setup,
    [Parameter(Mandatory=$true)][string]$ExpectedSha256,
    [Parameter(Mandatory=$true)][string]$ReportPath,
    [string]$Version='1.0.11'
)
$ErrorActionPreference='Stop'
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator PowerShell required.' }
$app='C:\Program Files\Medverse'
$dataRoot='C:\ProgramData\Medverse'
$exe=Join-Path $app 'service\medverse_service.exe'
$report=[ordered]@{ok=$false;version=$Version;checks=@()}
function Database-Command([string[]]$Arguments) {
    $saved=$ErrorActionPreference
    $ErrorActionPreference='Continue'
    try { $output=& $exe db @Arguments 2>&1 | Out-String; $code=$LASTEXITCODE } finally { $ErrorActionPreference=$saved }
    if($code -ne 0) { throw "Database support command failed: $output" }
}
function Fresh-Backup {
    $started=Get-Date
    Database-Command @('backup','--reason','manual')
    $file=Get-ChildItem -LiteralPath (Join-Path $dataRoot 'backups') -File -Filter '*manual*.dump' | Where-Object { $_.LastWriteTime -ge $started.AddSeconds(-2) } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if(-not $file) { throw 'New manual backup was not found.' }
    Database-Command @('verify',$file.FullName)
    return $file
}
try {
    if((Get-FileHash -LiteralPath $Setup -Algorithm SHA256).Hash -ne $ExpectedSha256) { throw 'Installer checksum mismatch.' }
    $signature=Get-AuthenticodeSignature -LiteralPath $Setup
    if($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne '41D7CE849DCAD02F547D9460FF622D3434141A03') { throw 'Unexpected installer signature/publisher.' }
    $fileVersion=(Get-Item -LiteralPath $Setup).VersionInfo
    # Inno exposes AppVersion as ProductVersion; this setup does not configure a
    # numeric VersionInfoVersion/FileVersion. Check its actual product resource.
    if($fileVersion.ProductVersion.Trim() -ne $Version) { throw 'Installer product resource version mismatch.' }
    $report.checks+='verified installer hash and pilot publisher'
    $health=Invoke-RestMethod 'http://127.0.0.1:8470/healthz' -TimeoutSec 5
    if($health.status -ne 'ok') { throw 'Existing app is not healthy.' }
    $report.from_version=$health.version
    if(-not (Invoke-RestMethod 'http://127.0.0.1:8470/api/update/safe' -TimeoutSec 5).safe) { throw 'Existing app is busy; upgrade deferred.' }
    $env:MEDVERSE_HOME=$dataRoot
    $env:MEDVERSE_PG_BIN=Join-Path $app 'pgsql\bin'
    $beforeKeys=@{}
    foreach($name in @('secret.key','db.key','pg_admin.key')) {
        $file=Join-Path $dataRoot ('config\'+$name)
        if(Test-Path -LiteralPath $file) { $beforeKeys[$name]=(Get-FileHash -LiteralPath $file).Hash }
    }
    if(-not $beforeKeys.ContainsKey('secret.key')) { throw 'Existing session secret is missing.' }
    $before=Fresh-Backup
    Database-Command @('drill','--file',$before.FullName)
    $beforeMeta=Get-Content -LiteralPath ([IO.Path]::ChangeExtension($before.FullName,'.json')) -Raw | ConvertFrom-Json
    $keyTables=@('clients','tenant_users','branches','products','product_batches','branch_stock','customers','suppliers','doctors','sales','sale_items','sale_payments','payments','purchases','purchase_bills','expenses')
    foreach($table in $keyTables) {
        if($null -eq $beforeMeta.row_counts.PSObject.Properties[$table]) { throw ('Backup is missing expected table count: '+$table) }
    }
    $report.backup=$before.Name
    $report.checks+='pre-upgrade backup checksum and separate-database restore drill passed'
    if(-not (Invoke-RestMethod 'http://127.0.0.1:8470/api/update/safe' -TimeoutSec 5).safe) { throw 'App became busy; upgrade deferred.' }
    $log=Join-Path (Split-Path $ReportPath -Parent) ('installed-upgrade-'+$Version+'.log')
    $process=Start-Process -FilePath $Setup -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/UPGRADE',('/LOG="'+$log+'"')) -Wait -PassThru
    $report.setup_exit=$process.ExitCode
    if($process.ExitCode -ne 0) { throw "Setup returned $($process.ExitCode); see $log. Backup retained." }
    $end=(Get-Date).AddSeconds(150)
    $healthy=$false
    while((Get-Date) -lt $end) {
        try { $health=Invoke-RestMethod 'http://127.0.0.1:8470/healthz' -TimeoutSec 3; if($health.status -eq 'ok' -and $health.version -eq $Version) { $healthy=$true;break } } catch {}
        Start-Sleep -Seconds 2
    }
    if(-not $healthy) { throw 'Upgraded service did not become healthy.' }
    $report.checks+='shipping installer exit zero; expected version healthy'
    $marker=Get-Content -LiteralPath (Join-Path $dataRoot 'config\install.json') -Raw | ConvertFrom-Json
    if($marker.version -ne $Version) { throw 'Install marker version mismatch.' }
    foreach($name in $beforeKeys.Keys) {
        if((Get-FileHash -LiteralPath (Join-Path $dataRoot ('config\'+$name))).Hash -ne $beforeKeys[$name]) { throw 'Persisted shop key changed.' }
    }
    $report.checks+='existing session and database keys unchanged'
    $lic=Invoke-RestMethod 'http://127.0.0.1:8470/api/license/status' -TimeoutSec 8
    if(-not $lic.has_shop -or $lic.state -ne 'valid' -or -not $lic.writable -or $lic.key_environment -ne 'prod') { throw 'Existing shop/production licence did not remain writable.' }
    $report.checks+='existing shop and valid writable production licence retained'
    $after=Fresh-Backup
    $afterMeta=Get-Content -LiteralPath ([IO.Path]::ChangeExtension($after.FullName,'.json')) -Raw | ConvertFrom-Json
    foreach($table in $keyTables) {
        if($null -eq $afterMeta.row_counts.PSObject.Properties[$table] -or $afterMeta.row_counts.$table -ne $beforeMeta.row_counts.$table) { throw ('Acceptance row count changed or missing in '+$table+'; check for concurrent business activity.') }
    }
    $report.compared_tables=$keyTables.Count
    $report.checks+='key-table row counts unchanged across shipping upgrade'
    $report.ok=$true
} catch { $report.error=$_.Exception.Message }
$report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
if(-not $report.ok) { throw "Upgrade acceptance failed; see $ReportPath" }
Write-Host 'PASS shipping installer upgrade; shop data preserved.' -ForegroundColor Green
