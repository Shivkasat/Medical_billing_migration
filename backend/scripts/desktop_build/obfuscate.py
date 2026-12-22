"""Conservative release-stage local-name transformation, not a security boundary.

Function/import/API/schema names and parameters remain stable. Dynamic scopes,
decorated functions, nested scopes and reflection-sensitive code are excluded.
No fake functions, execution wrappers, strings encryption or runtime dependency.
"""
from __future__ import annotations

import ast
import hashlib

REFLECTION = {'locals', 'globals', 'vars', 'dir', 'eval', 'exec', 'compile',
              'currentframe', '_getframe', 'getargvalues', 'getouterframes'}
UNSAFE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
          ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp,
          ast.Global, ast.Nonlocal, ast.Match, ast.Yield, ast.YieldFrom, ast.Await, ast.TypeAlias)


class _Rename(ast.NodeTransformer):
    def __init__(self, mapping):
        self.mapping = mapping

    def visit_Name(self, node):
        if node.id in self.mapping:
            node.id = self.mapping[node.id]
        return node

    def visit_ExceptHandler(self, node):
        if node.name in self.mapping:
            node.name = self.mapping[node.name]
        return self.generic_visit(node)


def transform(source: bytes, *, module: str, release: str):
    tree = ast.parse(source)
    functions = identifiers = 0
    # Module-level helpers only: avoid class attribute contracts and closures.
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef) or function.decorator_list:
            continue
        body = [node for statement in function.body for node in ast.walk(statement)]
        if any(isinstance(node, UNSAFE) for node in body):
            continue
        if any(isinstance(node, ast.ImportFrom) and any(alias.name in REFLECTION for alias in node.names) for node in body):
            continue
        if any(isinstance(node, ast.Name) and node.id in REFLECTION or
               isinstance(node, ast.Attribute) and (node.attr in REFLECTION or node.attr.startswith('f_')) for node in body):
            continue
        parameters = {arg.arg for arg in [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs]}
        parameters.update(arg.arg for arg in (function.args.vararg, function.args.kwarg) if arg)
        imported = {alias.asname or alias.name.split('.')[0] for node in body if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        bound = {node.id for node in body if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        bound.update(node.name for node in body if isinstance(node, ast.ExceptHandler) and node.name)
        candidates = sorted(bound - parameters - imported)
        occupied = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)} | parameters | imported
        mapping = {}
        for name in candidates:
            if name.startswith('__'):
                continue
            token = hashlib.sha256(f'{release}:{module}:{function.name}:{name}'.encode()).hexdigest()[:16]
            replacement = '_m' + token
            if replacement in occupied:
                continue
            mapping[name] = replacement
            occupied.add(replacement)
        if mapping:
            rewriter = _Rename(mapping)
            function.body = [rewriter.visit(statement) for statement in function.body]
            functions += 1
            identifiers += len(mapping)
    if not identifiers:
        return source, {'functions': 0, 'identifiers': 0}
    ast.fix_missing_locations(tree)
    return (ast.unparse(tree) + '\n').encode('utf-8'), {'functions': functions, 'identifiers': identifiers}
