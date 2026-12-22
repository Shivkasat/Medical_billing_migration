<#
Review or reversibly disable only the six stale QA rules identified by the
installed-storage audit. Does not change the installed LAN rules or PostgreSQL.
#>
param(
    [Parameter(Mandatory=$true)][string]$EvidencePath,
    [Parameter(Mandatory=$true)][string]$ReportPath,
    [switch]$Apply
)
$ErrorActionPreference='Stop'
trap {
    ($_ | Out-String) | Set-Content -LiteralPath ($ReportPath + '.error.txt') -Encoding UTF8
    exit 1
}
$repoRoot = Split-Path $PSScriptRoot -Parent
$buildRoot = [IO.Path]::GetFullPath((Join-Path $repoRoot 'backend\build'))
$allowed = @{}
foreach ($name in @('dist-cloud-1.0.10','dist-cloud-1.0.11','backup-native-21')) {
    $allowed[[IO.Path]::GetFullPath((Join-Path $buildRoot "$name\service\medverse_service.exe"))] = $(if ($name -eq 'backup-native-21') { 'Public' } else { 'Private' })
}
$entries = Get-Content -LiteralPath $EvidencePath -Raw | ConvertFrom-Json
if ($entries.Count -ne 6 -or @($entries.id | Select-Object -Unique).Count -ne 6) { throw 'Expected exactly the six audited unique QA identities.' }
$planned = @()
foreach ($entry in $entries) {
    $program = [IO.Path]::GetFullPath($entry.program)
    if (-not $allowed.ContainsKey($program) -or $entry.profile -ne $allowed[$program]) { throw 'Evidence contains an unapproved executable/profile.' }
    $rules = @(Get-NetFirewallRule -Name $entry.id -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq $entry.id })
    if ($rules.Count -eq 0) { $planned += @{id=$entry.id; state='already_absent'}; continue }
    if ($rules.Count -ne 1) { throw 'Ambiguous firewall identity.' }
    $rule = $rules[0]
    $filter = @($rule | Get-NetFirewallApplicationFilter)
    if ($filter.Count -ne 1 -or $filter[0].Program -ine $program -or "$($rule.Profile)" -ne $entry.profile -or "$($rule.Direction)" -ne 'Inbound' -or "$($rule.Action)" -ne 'Allow') {
        throw 'Audited rule changed since the audit; no changes were applied.'
    }
    $planned += @{id=$rule.Name; program=$filter[0].Program; profile="$($rule.Profile)"; enabled_before="$($rule.Enabled)"; state='planned'}
}
# Save exact reversible identities before changing anything.
$report = [ordered]@{applied=$false; operation='disable exact obsolete QA rules'; rules=$planned}
$report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
if ($Apply) {
    foreach ($entry in $planned) {
        if ($entry.state -ne 'planned') { continue }
        Get-NetFirewallRule -Name $entry.id | Where-Object { $_.Name -eq $entry.id } | Disable-NetFirewallRule | Out-Null
        $verified = Get-NetFirewallRule -Name $entry.id | Where-Object { $_.Name -eq $entry.id }
        if ("$($verified.Enabled)" -ne 'False') { throw 'QA firewall rule did not become disabled; inspect report.' }
        $entry.state='disabled'
    }
    $report.applied=$true
    $report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
}
Write-Output "Reviewed $($entries.Count) exact QA rules. Applied=$($report.applied). Evidence: $ReportPath"
