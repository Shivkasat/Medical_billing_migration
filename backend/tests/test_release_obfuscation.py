import ast
import inspect
import json
from pathlib import Path

from scripts.desktop_build.obfuscate import transform


def test_internal_bindings_change_while_keyword_and_output_contracts_remain():
    source = b'''def calculate(amount, *, discount=0):
    taxable_amount = amount - discount
    try:
        invoice_total = round(taxable_amount * 1.18, 2)
    except TypeError as failure:
        return {"error": str(failure)}
    return {"invoice_total": invoice_total}
'''
    transformed, report = transform(source, module='app/example.py', release='1.0.13')
    original, staged = {}, {}
    exec(source, original)
    exec(transformed, staged)
    assert str(inspect.signature(original['calculate'])) == str(inspect.signature(staged['calculate']))
    for amount, discount in [(100, 10), (0, 0), (-10, 2)]:
        assert original['calculate'](amount, discount=discount) == staged['calculate'](amount, discount=discount)
    assert report['identifiers'] == 3
    locals_ = set(staged['calculate'].__code__.co_varnames)
    assert not {'taxable_amount', 'invoice_total', 'failure'} & locals_
    assert transformed == transform(source, module='app/example.py', release='1.0.13')[0]
    assert len([n for n in ast.walk(ast.parse(transformed)) if isinstance(n, ast.FunctionDef)]) == 1


def test_reflection_decorators_and_nested_scopes_are_left_unchanged():
    for source in [b'def f(x):\n local = x\n return locals()\n',
                   b'@api.get("/path")\ndef f(query):\n local=query\n return local\n',
                   b'def f(x):\n local=x\n def inner(): return local\n return inner()\n',
                   b'def f(xs):\n local=[x for x in xs]\n return local\n']:
        transformed, report = transform(source, module='app/example.py', release='1.0.13')
        assert transformed == source and report['identifiers'] == 0


def test_production_stage_transforms_only_its_copy_and_compiles_every_module(tmp_path, monkeypatch):
    from scripts.desktop_build import stage
    backend = Path(__file__).resolve().parents[1]
    original = (backend / 'app/desktop/backup.py').read_bytes()
    registry = tmp_path / 'fixture-public.json'
    registry.write_text(json.dumps({'schema': 1, 'purpose': 'licence', 'environment': 'prod', 'token_alg': 'EdDSA', 'token_typ': 'medverse-licence/1',
                                   'keys': [{'kid': 'fixture-production', 'alg': 'Ed25519', 'status': 'active', 'public_key_b64': 'AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8='}]}))
    monkeypatch.setenv('MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE', str(registry))
    update_registry = tmp_path / 'update-public.json'
    update_registry.write_text(json.dumps({'purpose': 'update', 'environment': 'prod', 'keys': [
        {'kid': 'fixture-update', 'alg': 'Ed25519', 'status': 'active', 'public_key_b64': 'AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8='}]}))
    monkeypatch.setenv('MEDVERSE_UPDATE_PUBLIC_KEYS_FILE', str(update_registry))
    output = tmp_path / 'stage'
    report = stage.stage(backend, output, '1.0.13', production=True)
    assert report['obfuscation']['functions'] > 0 and report['obfuscation']['identifiers'] > 0
    for file in output.rglob('*.py'):
        compile(file.read_bytes(), str(file), 'exec')
    assert (backend / 'app/desktop/backup.py').read_bytes() == original
