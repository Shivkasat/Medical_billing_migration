<# Normal-user launcher acceptance against a protected, isolated virtual service.
Run unprivileged; only the unique QA service setup requests Windows elevation. #>
param(
    [Parameter(Mandatory=$true)][string]$DistRoot,
    [Parameter(Mandatory=$true)][string]$PgRoot,
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$ReportPath
)
$ErrorActionPreference='Stop'
if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this launcher drill from a normal, non-elevated PowerShell.'
}
$repoRoot = Split-Path $PSScriptRoot -Parent
$ReportPath = [IO.Path]::GetFullPath($ReportPath)
$readyPath = $ReportPath + '.ready.json'
$resultPath = $ReportPath + '.gui-result.json'
if ((Test-Path -LiteralPath $ReportPath) -or (Test-Path -LiteralPath $readyPath)) { throw 'Use a fresh evidence path.' }
$helper = Join-Path $PSScriptRoot 'validate-native-service.ps1'
$arguments = '-NoProfile -ExecutionPolicy Bypass -File "'+$helper+'" -DistRoot "'+[IO.Path]::GetFullPath($DistRoot)+'" -PgRoot "'+[IO.Path]::GetFullPath($PgRoot)+'" -Version "'+$Version+'" -ReportPath "'+$ReportPath+'" -GuiHandshake'
$fixture = Start-Process powershell.exe -ArgumentList $arguments -Verb RunAs -WindowStyle Normal -PassThru
$deadline = (Get-Date).AddMinutes(6)
while (-not (Test-Path -LiteralPath $readyPath) -and -not $fixture.HasExited -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
if (-not (Test-Path -LiteralPath $readyPath)) { throw 'Protected service never reported ready; inspect the native fixture report/UAC prompt.' }
$ready = Get-Content -LiteralPath $readyPath -Raw | ConvertFrom-Json
$work = [IO.Path]::ChangeExtension($ReportPath,'gui')
$gui = @{ok=$false; report=(Join-Path $work 'report.json'); normal_user=$true}
Push-Location (Join-Path $repoRoot 'backend')
try {
    $python = Join-Path $repoRoot '.venv\Scripts\python.exe'
    $savedPreference=$ErrorActionPreference
    $ErrorActionPreference='Continue'
    try {
        & $python -m scripts.validate_native_launcher --service (Join-Path $ready.app 'service\medverse_service.exe') --launcher (Join-Path $ready.app 'launcher\medverse_launcher.exe') --pg-bin (Join-Path $ready.app 'pgsql\bin') --work $work --server-url $ready.server_url --home $ready.home *> ($ReportPath+'.gui.log')
        $gui.ok = $LASTEXITCODE -eq 0
    } finally { $ErrorActionPreference=$savedPreference }
} finally {
    Pop-Location
    $gui | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
}
$fixture.WaitForExit()
if ($fixture.ExitCode -ne 0 -or -not $gui.ok) { throw "Protected service/normal-user GUI acceptance failed; see $ReportPath" }
Write-Output "PASS protected normal-user GUI and service acceptance: $ReportPath"
