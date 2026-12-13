# Run in Administrator PowerShell on an explicitly designated test PC.
$ErrorActionPreference = 'Stop'
$certificatePath = Join-Path $PSScriptRoot 'Mediverese_Pilot_Publisher.cer'
$certificate = Get-PfxCertificate -FilePath $certificatePath
$expected = '41D7CE849DCAD02F547D9460FF622D3434141A03'
if ($certificate.Thumbprint -ne $expected) {
    throw 'The pilot publisher certificate does not match the expected fingerprint.'
}
if ($certificate.NotAfter -le (Get-Date)) {
    throw 'The pilot publisher certificate has expired.'
}
Import-Certificate -FilePath $certificatePath -CertStoreLocation Cert:/LocalMachine/Root | Out-Null
Import-Certificate -FilePath $certificatePath -CertStoreLocation Cert:/LocalMachine/TrustedPublisher | Out-Null
Write-Output 'Pilot publisher trusted on this test PC. Installer and updater signature checks remain enabled.'
