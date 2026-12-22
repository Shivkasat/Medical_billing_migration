<#
Read-only installed desktop audit. Never changes ACLs, services, task settings,
database rows or application files. Writes metadata evidence only to ReportPath.
Secret file contents, database contents and raw environment values are excluded.
#>
param(
    [string]$HomePath = 'C:\ProgramData\Medverse',
    [string]$AppPath = 'C:\Program Files\Medverse',
    [Parameter(Mandatory=$true)][string]$ReportPath,
    [switch]$NormalTokenOnly
)
$ErrorActionPreference = 'Stop'
$serviceSid = ([Security.Principal.NTAccount]'NT SERVICE\Medverse').Translate([Security.Principal.SecurityIdentifier]).Value
$adminSids = @('S-1-5-18','S-1-5-32-544','S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if(-not $elevated -and -not $NormalTokenOnly) { throw 'Full metadata scan requires Administrator PowerShell. Use -NormalTokenOnly for non-elevated probes.' }
if($NormalTokenOnly) {
    if($elevated) { throw 'Normal-token probes must not run elevated.' }
    if(-not ('MedverseReadOnlyAccessProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MedverseReadOnlyAccessProbe {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern IntPtr CreateFileW(string path, uint access, uint sharing, IntPtr attributes, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(IntPtr handle);
    public static int Check(string path, uint access) {
        // OPEN_EXISTING + share R/W/delete. No ReadFile/WriteFile, no delete flag,
        // no file creation and no security-descriptor mutation are used.
        IntPtr handle=CreateFileW(path,access,7,IntPtr.Zero,3,0x02000000,IntPtr.Zero);
        if(handle==new IntPtr(-1)) return Marshal.GetLastWin32Error();
        CloseHandle(handle); return 0;
    }
}
'@
    }
    $probes=@()
    foreach($path in @($HomePath,(Join-Path $HomePath 'config\secret.key'),(Join-Path $HomePath 'config\db.key'),(Join-Path $HomePath 'config\pg_admin.key'),(Join-Path $HomePath 'config\medverse.env'),(Join-Path $HomePath 'config\install.json'),(Join-Path $HomePath 'config\updater.json'),(Join-Path $HomePath 'data\pgdata'),(Join-Path $HomePath 'backups'),(Join-Path $HomePath 'license'),(Join-Path $HomePath 'service\Medverse.xml'),(Join-Path $HomePath 'updates'),(Join-Path $AppPath 'service\medverse_service.exe'),(Join-Path $AppPath 'launcher\medverse_launcher.exe'),(Join-Path $AppPath 'updater\medverse_updater.exe'))) {
        $results=@{}
        foreach($right in @(@('read',1),@('write',2),@('delete',65536),@('change_acl',262144))) {
            $errorCode=[MedverseReadOnlyAccessProbe]::Check($path,[uint32]$right[1])
            $results[$right[0]]=@{allowed=($errorCode -eq 0);windows_error=$errorCode}
        }
        $probes+=@{path=$path;access=$results}
    }
    @{captured_utc=[DateTime]::UtcNow.ToString('o');elevated=$false;read_only=$true;no_file_contents_read=$true;probes=$probes}|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $ReportPath -Encoding UTF8
    Write-Output ('Normal-token handle-only probes recorded: '+$probes.Count)
    return
}
$report = [ordered]@{ captured_utc=[DateTime]::UtcNow.ToString('o'); elevated=$elevated; service_sid=$serviceSid; read_only=$true; roots=@(); errors=@(); service=$null; listeners=@(); tasks=@(); firewall=@(); environment_names=@(); database_settings=@{}; host_posture=@{} }
function Read-AclRecord([string]$Path,[string]$Policy) {
    try {
        $acl=Get-Acl -LiteralPath $Path
        $owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
        $raw=[Security.AccessControl.RawSecurityDescriptor]::new($acl.Sddl)
        $allowedWriters=if($Policy -eq 'private' -or $Policy -eq 'runtime') { @($adminSids)+$serviceSid } else { @($adminSids) }
        $unexpected=@();$readers=@();$writers=@()
        foreach($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
            if($rule.AccessControlType -ne 'Allow' -or ($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly)) { continue }
            $rights=[long]$rule.FileSystemRights
            $sid=$rule.IdentityReference.Value
            if($rights -band 0x500D0156) {
                $writers+=$sid
                if($allowedWriters -notcontains $sid) { $unexpected+=[ordered]@{sid=$sid;rights=$rule.FileSystemRights.ToString();inherited=$rule.IsInherited} }
            }
            if(($rights -band 0x80000001) -and $allowedWriters -notcontains $sid) { $readers+=$sid }
        }
        return [ordered]@{path=$Path;owner=$owner;protected=$acl.AreAccessRulesProtected;sddl=$acl.Sddl;null_dacl=($null -eq $raw.DiscretionaryAcl);writers=@($writers|Select-Object -Unique);unexpected_writers=$unexpected;other_readers=@($readers|Select-Object -Unique);trusted_owner=($allowedWriters -contains $owner)}
    } catch { return [ordered]@{path=$Path;error=$_.Exception.GetType().Name} }
}
foreach($rootPath in @($HomePath,$AppPath)) {
    $rootReport=[ordered]@{path=$rootPath;items=0;acl_errors=@();reparse_points=@();unexpected_writers=@();unexpected_owners=@();private_readers=@();root_acl=$null;representative_acls=@();executables=@()}
    if(-not(Test-Path -LiteralPath $rootPath)) { $rootReport.missing=$true;$report.roots+=$rootReport;continue }
    $queue=[Collections.Generic.Queue[string]]::new();$queue.Enqueue($rootPath)
    while($queue.Count) {
        $path=$queue.Dequeue()
        try { $item=Get-Item -LiteralPath $path -Force } catch { $rootReport.acl_errors+=@{path=$path;error=$_.Exception.GetType().Name};continue }
        $rootReport.items++
        if($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { $rootReport.reparse_points+=$path;continue }
        $relative=$path.Substring($rootPath.Length).TrimStart('\')
        $policy='execution'
        if($rootPath -eq $HomePath -and $relative -match '^(config|data|backups|license)(\\|$)') { $policy='private' }
        if($rootPath -eq $HomePath -and $relative -match '^logs(\\|$)') { $policy='runtime' }
        if($path -eq (Join-Path $HomePath 'config\install.json') -or $path -eq (Join-Path $HomePath 'config\updater.json')) { $policy='policy' }
        $record=Read-AclRecord $path $policy
        if($path -eq $rootPath) { $rootReport.root_acl=$record }
        if($record.error) { $rootReport.acl_errors+=$record;continue }
        if($record.null_dacl -or $record.unexpected_writers.Count) { $rootReport.unexpected_writers+=$record }
        if(-not $record.trusted_owner) { $rootReport.unexpected_owners+=$record }
        if($policy -eq 'private' -and $record.other_readers.Count) { $rootReport.private_readers+=$record }
        if($item.PSIsContainer -and $item.Parent.FullName -eq $rootPath -or $relative -match '^config\\(medverse.env|install.json|updater.json|secret.key|db.key|pg_admin.key|backup-recovery-key.json)$' -or $relative -match '^service\\Medverse\.(exe|xml)$') { $rootReport.representative_acls+=$record }
        if($item.PSIsContainer) {
            try { foreach($child in Get-ChildItem -LiteralPath $path -Force) { $queue.Enqueue($child.FullName) } } catch { $rootReport.acl_errors+=@{path=$path;error=$_.Exception.GetType().Name} }
        } elseif($item.Extension -eq '.exe' -and ($item.Name -like 'medverse_*' -or $item.Name -in @('Medverse.exe','WinSW-x64.exe','postgres.exe','pg_ctl.exe'))) {
            try {
                $sig=Get-AuthenticodeSignature -LiteralPath $path
                $rootReport.executables+=@{path=$path;version=([string]$item.VersionInfo.ProductVersion).Trim();sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash;signature=$sig.Status.ToString();publisher=if($sig.SignerCertificate){$sig.SignerCertificate.Subject}else{$null}}
            } catch { $report.errors+=@{check='executable_metadata';path=$path;error=$_.Exception.GetType().Name} }
        }
    }
    $report.roots+=$rootReport
}
try {
    $svc=Get-CimInstance Win32_Service -Filter "Name='Medverse'"
    $report.service=$svc|Select-Object Name,State,StartMode,StartName,PathName,ProcessId
    $report.service_security=@{sddl=(& sc.exe sdshow Medverse|Out-String).Trim();sid_type=(& sc.exe qsidtype Medverse|Out-String).Trim();required_privileges=(& sc.exe qprivs Medverse|Out-String).Trim()}
    $all=@(Get-CimInstance Win32_Process|Select-Object ProcessId,ParentProcessId,Name)
    $ids=@([int]$svc.ProcessId)
    do { $new=@($all|Where-Object{$ids -contains [int]$_.ParentProcessId -and $ids -notcontains [int]$_.ProcessId}|ForEach-Object{[int]$_.ProcessId});$ids+=$new } while($new.Count)
    $report.listeners=@(Get-NetTCPConnection -State Listen|Where-Object{$ids -contains [int]$_.OwningProcess}|Select-Object LocalAddress,LocalPort,OwningProcess)
    # pg_ctl exits after starting a detached postmaster. Parent-tree traversal
    # alone must not be presented as a complete PostgreSQL listener inventory.
    $postgresIds=@($all|Where-Object{$_.Name -eq 'postgres.exe'}|ForEach-Object{[int]$_.ProcessId})
    $report.postgres_listeners=@(Get-NetTCPConnection -State Listen|Where-Object{$postgresIds -contains [int]$_.OwningProcess}|Select-Object LocalAddress,LocalPort,OwningProcess)
    $report.postgres_services=@(Get-CimInstance Win32_Service|Where-Object{$_.Name -match 'postgres'}|Select-Object Name,State,StartName,PathName,ProcessId)
    $keyAcl=Get-Acl 'HKLM:\SYSTEM\CurrentControlSet\Services\Medverse'
    $report.service_registry_acl=@{owner=$keyAcl.Owner;sddl=$keyAcl.Sddl}
} catch { $report.errors+=@{check='service_and_listeners';error=$_.Exception.GetType().Name} }
try {
    foreach($task in Get-ScheduledTask|Where-Object{$_.TaskName -like 'Medverse*' -or $_.TaskPath -like '\Medverse\*'}) {
        $taskPath=Join-Path "$env:SystemRoot\System32\Tasks" (($task.TaskPath.Trim('\')+'\'+$task.TaskName).Trim('\'))
        $report.tasks+=@{name=$task.TaskName;path=$task.TaskPath;state=$task.State.ToString();principal=$task.Principal.UserId;run_level=$task.Principal.RunLevel.ToString();actions=@($task.Actions|Select-Object Execute,WorkingDirectory);acl=(Read-AclRecord $taskPath 'execution')}
    }
} catch { $report.errors+=@{check='scheduled_tasks';error=$_.Exception.GetType().Name} }
try {
    foreach($rule in Get-NetFirewallRule -DisplayName 'Medverse*') {
        $port=$rule|Get-NetFirewallPortFilter;$program=$rule|Get-NetFirewallApplicationFilter;$address=$rule|Get-NetFirewallAddressFilter
        $report.firewall+=@{id=$rule.Name;name=$rule.DisplayName;enabled=$rule.Enabled.ToString();direction=$rule.Direction.ToString();action=$rule.Action.ToString();profile=$rule.Profile.ToString();protocol=$port.Protocol;local_port=$port.LocalPort;program=$program.Program;local_address=$address.LocalAddress;remote_address=$address.RemoteAddress}
    }
} catch { $report.errors+=@{check='firewall';error=$_.Exception.GetType().Name} }
try {
    $envPath=Join-Path $HomePath 'config\medverse.env'
    $report.environment_names=@([IO.File]::ReadAllLines($envPath)|ForEach-Object{if($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*='){$matches[1]}}|Sort-Object -Unique)
    $hba=Join-Path $HomePath 'data\pgdata\pg_hba.conf'
    $report.database_settings.hba=@([IO.File]::ReadAllLines($hba)|ForEach-Object {
        $parts=($_.Trim() -split '\s+')
        if($parts[0] -in @('host','hostssl','hostnossl') -and $parts.Count -ge 5){@{kind=$parts[0];address=$parts[3];authentication=$parts[4]}}
        elseif($parts[0] -eq 'local' -and $parts.Count -ge 4){@{kind='local';authentication=$parts[3]}}
    })
} catch { $report.errors+=@{check='sanitized_configuration';error=$_.Exception.GetType().Name} }
try { $volume=Get-BitLockerVolume -MountPoint 'C:';$report.host_posture.disk_encryption=$volume|Select-Object VolumeStatus,ProtectionStatus,EncryptionMethod } catch { $report.host_posture.disk_encryption='unavailable' }
try { $report.host_posture.defender=Get-MpComputerStatus|Select-Object AntivirusEnabled,RealTimeProtectionEnabled,IsTamperProtected } catch { $report.host_posture.defender='unavailable' }
$outputPath=[IO.Path]::GetFullPath($ReportPath)
$report.completed_utc=[DateTime]::UtcNow.ToString('o')
$report|ConvertTo-Json -Depth 12|Set-Content -LiteralPath $outputPath -Encoding UTF8
$report.roots|ForEach-Object{[pscustomobject]@{Root=$_.path;Items=$_.items;AclErrors=$_.acl_errors.Count;UnexpectedWriters=$_.unexpected_writers.Count;UnexpectedOwners=$_.unexpected_owners.Count;PrivateReaders=$_.private_readers.Count;ReparsePoints=$_.reparse_points.Count}}|Format-Table -AutoSize
Write-Output "Read-only audit report: $outputPath"
