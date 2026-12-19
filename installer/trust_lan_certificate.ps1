<# Trust only this installation's generated, name-constrained LAN CA.
   Called by elevated setup after the LAN service becomes ready. Does not disable TLS checks.
#>
param(
    [Parameter(Mandatory=$true)][Alias('Home')][string]$ServiceHome,
    [ValidateSet('trust','remove')][string]$Action='trust',
    [switch]$ValidateOnly,
    [string]$ValidatorPython,
    [string]$ValidatorBackend
)
$ErrorActionPreference='Stop'
$tlsDirectory=Join-Path $ServiceHome 'config\tls'
$certificatePath=Join-Path $tlsDirectory 'ca.pem'
$recordPath=Join-Path $tlsDirectory 'local-root-thumbprint.txt'
$store=$null
try {
    if (($ValidatorPython -or $ValidatorBackend) -and -not $ValidateOnly) { throw 'Test validator overrides require ValidateOnly.' }
    if ($Action -eq 'remove') {
        if (-not (Test-Path -LiteralPath $recordPath -PathType Leaf)) { exit 0 }
        $thumbprint=(Get-Content -LiteralPath $recordPath -Raw).Trim()
        if ($thumbprint -notmatch '^[A-Fa-f0-9]{40}$') { throw 'Invalid saved LAN CA fingerprint.' }
    } else {
        $pem=Get-Content -LiteralPath $certificatePath -Raw
        $base64=$pem -replace '-----BEGIN CERTIFICATE-----|-----END CERTIFICATE-----|\s',''
        $certificate=[System.Security.Cryptography.X509Certificates.X509Certificate2]::new([Convert]::FromBase64String($base64))
        if ($certificate.Subject -notmatch '^CN=Medverse LAN CA .+, O=Medverse$' -or $certificate.Issuer -ne $certificate.Subject) {
            throw 'This is not a locally generated Medverse LAN CA.'
        }
        $basic=$certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.19' }
        $constraints=$certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.30' }
        if (-not $basic -or -not $basic.CertificateAuthority -or -not $constraints -or -not $constraints.Critical) {
            throw 'LAN CA must be a CA with critical name constraints.'
        }
        if ($certificate.NotBefore -gt (Get-Date) -or $certificate.NotAfter -le (Get-Date)) { throw 'LAN CA is not currently valid.' }
        if ($ValidatorPython) {
            $validation=& $ValidatorPython -c 'import sys;sys.path.insert(0,sys.argv.pop(1));from app.desktop.installer_tool import main;sys.exit(main(sys.argv[1:]))' $ValidatorBackend validate-lan-ca --file $certificatePath
        } else {
            $validator=Join-Path (Split-Path $PSScriptRoot -Parent) 'service\medverse_service.exe'
            $validation=& $validator tool validate-lan-ca --file $certificatePath
        }
        if ($LASTEXITCODE -ne 0) { throw 'LAN CA exact constraint validation failed.' }
        $validated=$validation | ConvertFrom-Json
        $sha=[System.Security.Cryptography.SHA256]::Create()
        try { $actual=([BitConverter]::ToString($sha.ComputeHash($certificate.RawData))).Replace('-','').ToLowerInvariant() } finally { $sha.Dispose() }
        if ($validated.sha256 -ne $actual) { throw 'LAN CA changed during validation.' }
        $thumbprint=$certificate.Thumbprint
    }
    if ($ValidateOnly) { Write-Output 'LAN CA validation passed; no trust store changed.'; exit 0 }
    $store=[System.Security.Cryptography.X509Certificates.X509Store]::new('Root','LocalMachine')
    $store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadWrite)
    $matches=$store.Certificates.Find([System.Security.Cryptography.X509Certificates.X509FindType]::FindByThumbprint,$thumbprint,$false)
    if ($Action -eq 'trust') {
        if ($matches.Count -eq 0) { $store.Add($certificate) }
        Set-Content -LiteralPath $recordPath -Value $thumbprint -Encoding ASCII
        Write-Output 'This installation LAN CA is trusted; TLS validation remains enabled.'
    } else {
        foreach ($entry in $matches) {
            if ($entry.Subject -match '^CN=Medverse LAN CA .+, O=Medverse$') { $store.Remove($entry) }
        }
        Remove-Item -LiteralPath $recordPath -Force
        Write-Output 'This installation LAN CA trust was removed.'
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($store) { $store.Close() }
}
