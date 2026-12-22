"""Compile a clearly labelled, isolated copy of the shipping Inno installer.

Only QA names/paths, allocated ports and the non-mutating firewall-status probe
are substituted. Never distribute this unsigned QA installer. Customer payload
files and their vendor-signed catalogues are unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import uuid


def port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


def prepare(dist, pg_root, version, work):
    repo = Path(__file__).resolve().parents[2]
    work = Path(work).resolve()
    work.relative_to((repo / 'backend/build').resolve())
    if work.exists():
        raise RuntimeError('Use a fresh evidence directory.')
    dist, pg_root = Path(dist).resolve(), Path(pg_root).resolve()
    for role in ('service', 'launcher', 'updater'):
        if not (dist / role / '.medverse-files.json').is_file():
            raise RuntimeError('The drill requires authenticated production payloads.')
    tag = 'MedverseInstallerQA' + uuid.uuid4().hex[:12]
    app_port, pg_port = port(), port()
    while pg_port == app_port:
        pg_port = port()
    source = (repo / 'installer/medverse.iss').read_text(encoding='utf-8')
    text = source
    changes = []
    def replace(old, new, *, required=True):
        nonlocal text
        count = text.count(old)
        if required and not count:
            raise RuntimeError('Installer isolation anchor changed: ' + old)
        text = text.replace(old, new)
        changes.append({'anchor': old, 'count': count})
    replace('AppId={{6E1C3B0A-5B7D-4C58-9D2A-3F1D5C8A7E41}', 'AppId={{' + str(uuid.uuid4()).upper() + '}')
    replace('#define AppName "Medivere"', '#define AppName "Medivere QA ' + tag + '"')
    replace('DefaultDirName={autopf}\\Medverse', 'DefaultDirName={autopf}\\' + tag)
    replace('DefaultGroupName=Medverse', 'DefaultGroupName=' + tag)
    replace('OutputBaseFilename=Medverse_Setup', 'OutputBaseFilename=Medverse_QA_Setup')
    replace('{commonappdata}\\Medverse', '{commonappdata}\\' + tag)
    replace("MarkerRel = '\\Medverse\\config\\install.json'", "MarkerRel = '\\" + tag + "\\config\\install.json'")
    replace('Medverse\\Check for updates', tag + '\\Check for updates')
    for action in ('stop', 'install', 'start', 'uninstall'):
        replace('-Action ' + action, '-ServiceName ' + tag + (' -Port ' + str(app_port) if action == 'start' else '') + ' -Action ' + action)
    replace('--service-name Medverse', '--service-name ' + tag)
    replace('tool secure-execution ', 'tool secure-execution --service-account "NT SERVICE\\' + tag + '" ')
    # The source is Pascal strings, so embedded double quotes above are literal.
    replace("'tool firewall remove'", "'tool firewall status'")
    replace('http://127.0.0.1:8470', 'http://127.0.0.1:' + str(app_port), required=False)
    if '{commonappdata}\\Medverse\"' in text or '--service-name Medverse ' in text:
        raise RuntimeError('Unisolated shipping identity remains.')
    work.mkdir(parents=True)
    script = work / 'Medverse_QA.iss'
    script.write_text(text, encoding='utf-8')
    compiler = next((Path(base) / ('Inno Setup ' + version) / 'ISCC.exe'
                     for base in (os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)'), os.environ.get('ProgramFiles', 'C:/Program Files'))
                     for version in ('6', '7') if (Path(base) / ('Inno Setup ' + version) / 'ISCC.exe').is_file()), None)
    if compiler is None:
        raise RuntimeError('Inno compiler not found.')
    defines = {'AppVersion': version, 'ServiceDist': dist / 'service', 'LauncherDist': dist / 'launcher',
               'UpdaterDist': dist / 'updater', 'UpdateKeysFile': dist / 'updater/update_public_keys.json',
               'PgDist': pg_root, 'WinSwExe': 'C:/Tools/WinSW-x64.exe', 'RepoRoot': repo, 'OutDir': work / 'setup',
               'UpdateBaseUrl': 'https://mediverese.pages.dev/downloads',
               'LicenseServerUrl': 'https://mediverese-licence.mediverese-licence-worker.workers.dev',
               'TrustedThumbprints': '41D7CE849DCAD02F547D9460FF622D3434141A03', 'UpdateChannel': 'beta'}
    with (work / 'compile.log').open('wb') as log:
        result = subprocess.run([str(compiler), *['/D' + key + '=' + str(value) for key, value in defines.items()], str(script)],
                                stdout=log, stderr=subprocess.STDOUT, timeout=1200)
    if result.returncode:
        raise RuntimeError('QA installer compilation failed; inspect compile.log.')
    setup = work / 'setup/Medverse_QA_Setup.exe'
    with setup.open('rb') as stream:
        setup_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    fixture = {'schema': 1, 'qa_only': True, 'tag': tag, 'version': version, 'work': str(work),
               'setup': str(setup), 'setup_sha256': setup_digest,
               'app_dir': str(Path(os.environ['ProgramFiles']) / tag),
               'home': str(Path(os.environ['ProgramData']) / tag), 'app_port': app_port, 'pg_port': pg_port,
               'source_iss_sha256': hashlib.sha256(source.encode()).hexdigest(), 'isolations': changes}
    (work / 'fixture.json').write_text(json.dumps(fixture, indent=2))
    print(work / 'fixture.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist', type=Path, required=True)
    parser.add_argument('--pg-root', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.dist, args.pg_root, args.version, args.work)
