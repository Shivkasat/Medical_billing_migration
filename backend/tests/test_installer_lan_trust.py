"""Validate real generated CA inputs without writing to a Windows trust store."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import ipaddress

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from app.desktop.lan_cert import make_ca

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows installer certificate validation')
SCRIPT=Path(__file__).resolve().parents[2]/'installer/trust_lan_certificate.ps1'


def invoke(tmp_path, cert):
    folder=tmp_path/'config/tls';folder.mkdir(parents=True)
    (folder/'ca.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(SCRIPT),'-Home',str(tmp_path),'-ValidateOnly', '-ValidatorPython',sys.executable,'-ValidatorBackend',str(SCRIPT.parent.parent/'backend')],capture_output=True,text=True,timeout=20)


def test_generated_name_constrained_ca_is_validated_without_installing_it(tmp_path):
    cert,_=make_ca('QA-PC','QA-PC')
    result=invoke(tmp_path,cert)
    assert result.returncode==0,result.stderr
    assert 'no trust store changed' in result.stdout
    assert not (tmp_path/'config/tls/local-root-thumbprint.txt').exists()


def test_unconstrained_ca_with_the_same_brand_name_is_rejected(tmp_path):
    original,_=make_ca('QA-PC','QA-PC')
    key=ec.generate_private_key(ec.SECP256R1())
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(original.subject).issuer_name(original.subject).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True).sign(key,hashes.SHA256()))
    result=invoke(tmp_path,cert)
    assert result.returncode!=0
    assert 'critical name constraints' in result.stderr


@pytest.mark.parametrize('offset_days',[-4000,1])
def test_expired_or_not_yet_valid_ca_is_rejected(tmp_path,offset_days):
    cert,_=make_ca('QA-PC','QA-PC',now=datetime.now(timezone.utc)+timedelta(days=offset_days))
    result=invoke(tmp_path,cert)
    assert result.returncode!=0
    assert 'not currently valid' in result.stderr


@pytest.mark.parametrize('change', ['public-ip', 'public-dns', 'intermediate-ca', 'excluded'])
def test_exact_constraint_contract_is_required(tmp_path, change):
    original, _ = make_ca('QA-PC', 'QA-PC')
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (x509.CertificateBuilder().subject_name(original.subject).issuer_name(original.subject).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(original.not_valid_before_utc).not_valid_after(original.not_valid_after_utc))
    for ext in original.extensions:
        value = ext.value
        if isinstance(value, x509.BasicConstraints) and change == 'intermediate-ca':
            value = x509.BasicConstraints(ca=True, path_length=1)
        if isinstance(value, x509.NameConstraints):
            permitted = list(value.permitted_subtrees)
            if change == 'public-ip':
                permitted.append(x509.IPAddress(ipaddress.ip_network('0.0.0.0/0')))
            elif change == 'public-dns':
                permitted.append(x509.DNSName('example.com'))
            value = x509.NameConstraints(permitted, [x509.DNSName('blocked.local')] if change == 'excluded' else None)
        builder = builder.add_extension(value, critical=ext.critical)
    result = invoke(tmp_path, builder.sign(key, hashes.SHA256()))
    assert result.returncode != 0
    assert 'exact constraint validation failed' in result.stderr
