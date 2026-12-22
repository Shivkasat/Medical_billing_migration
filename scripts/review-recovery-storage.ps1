<# Read-only support inventory. Never deletes a rollback set or shop backup.
An inventory file's presence is not evidence that the stored files still verify.
Run in an Administrator PowerShell for installed ProgramData access. #>
param(
    [Alias('Home')][string]$DataHome = (Join-Path $env:ProgramData 'Medverse'),
    [string]$ReportPath
)
$ErrorActionPreference='Stop'
$root = Join-Path ([IO.Path]::GetFullPath($DataHome)) 'updates\previous_app'
$items = @()
if (Test-Path -LiteralPath $root) {
    if ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked recovery root refused.' }
    foreach ($directory in Get-ChildItem -LiteralPath $root -Directory -Force) {
        $linked = [bool]($directory.Attributes -band [IO.FileAttributes]::ReparsePoint)
        $manifest = $directory.FullName + '.inventory.json'
        $recorded = -not $linked -and (Test-Path -LiteralPath $manifest -PathType Leaf)
        $items += [ordered]@{
            snapshot=$directory.Name
            path=$directory.FullName
            modified_utc=$directory.LastWriteTimeUtc.ToString('o')
            inventory_present=$recorded
            state=$(if ($linked) { 'linked_path_refused' } elseif ($recorded) { 'inventory_recorded_not_reverified' } else { 'legacy_preserved_for_review' })
            deletion_performed=$false
        }
    }
}
$report = [ordered]@{schema=1; read_only=$true; root=$root; sets=@($items); policy='Keep current recovery set; preserve legacy, damaged or locked sets for reviewed support recovery. No automatic legacy deletion.'}
$json = $report | ConvertTo-Json -Depth 5
if ($ReportPath) { $json | Set-Content -LiteralPath $ReportPath -Encoding UTF8 }
Write-Output $json
