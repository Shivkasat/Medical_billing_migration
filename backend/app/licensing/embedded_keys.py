"""Embedded licence PUBLIC keys (build-time config, not a secret). Step S3b.

Source of truth: license-server/keys/license_public_keys.json. This module is that file as a Python literal (a .py file is
compiled into the Nuitka build with no data-file setting); tests/test_licence_keys.py fails when the two differ.
The shipped content is the DEV key (environment "dev"). Before a release replace it with the production file and
check that the key environment is "prod" (PENDING, see PROGRESS.md). Never put a private key here.
"""
KEY_FILE = {'schema': 1,
 'purpose': 'licence',
 'environment': 'dev',
 'token_alg': 'EdDSA',
 'token_typ': 'medverse-licence/1',
 'keys': [{'kid': 'lic-dev-1',
           'alg': 'Ed25519',
           'public_key_b64': 'PFMkOsdQU1wE5nm5KaUqa2A0xe0ibCChmAjbM1Eozeo=',
           'status': 'retiring',
           'note': 'DEV KEY ONLY. The private half was generated in the build sandbox and is NOT delivered. '
                   'Generate your own dev key (cli gen-keypair) or the production key in AWS KMS.'},
          {'kid': 'lic-dev-2',
           'alg': 'Ed25519',
           'public_key_b64': 'jIU2+I+MXpiQDoTikEa+cWPn4iWi2aSHQ4d+EGVUm3M=',
           'status': 'active'}]}
