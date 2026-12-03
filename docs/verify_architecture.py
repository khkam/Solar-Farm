"""Offline architecture inventory check. Run with any Python 3.10+ interpreter."""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'virtual-solar-farm/backend'


def source_routes():
    tree = ast.parse((BACKEND / 'vsf_platform/app.py').read_text(encoding='utf-8-sig'))
    rows = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'routes' for t in node.targets):
            rows += [(r[0], '/api/v1' + r[1], r[2]) for r in ast.literal_eval(node.value)]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and isinstance(d.func.value, ast.Name) and d.func.value.id == 'app' and d.func.attr in {'get', 'post', 'patch'}:
                    path = ast.literal_eval(d.args[0])
                    tool = 'create_incident' if node.name == 'create_incident' else None
                    rows.append((d.func.attr.upper(), path, tool))
    return rows


def verify():
    path = ROOT / 'docs/architecture.html'
    assert path.exists(), 'Missing offline architecture.html'
    html = path.read_text(encoding='utf-8')
    match = re.search(r'<script id="architecture-data" type="application/json">(.*?)</script>', html, re.S)
    assert match, 'Missing embedded inventory'
    data = json.loads(match[1])
    actual = source_routes()
    expected = {(m, p, t) for m, p, t in actual}
    published = {(r['method'], r['path'], r['tool']) for r in data['endpoints']}
    assert len(actual) == len(expected) == len(data['endpoints']) == 50
    assert expected == published, f'Route drift: {expected ^ published}'
    exported = json.loads((BACKEND / 'agent-tools/tools.json').read_text(encoding='utf-8-sig'))
    roles = json.loads((BACKEND / 'agent-tools/roles.json').read_text(encoding='utf-8-sig'))
    assert len(exported) == len(data['tools']) == 35
    assert {t['name']: t for t in exported} == {t['name']: t for t in data['tools']}
    assert roles == data['roles']
    assert {r: len(v) for r, v in roles.items()} == {'pe': 27, 'ops': 24, 'mgr': 27}
    contracts = ast.parse((BACKEND / 'vsf_platform/contracts.py').read_text(encoding='utf-8-sig'))
    definitions = []
    for node in ast.walk(contracts):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEFINITIONS' for t in node.targets):
            definitions.extend(e.elts[0].value for e in node.value.elts)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and isinstance(node.value.func.value, ast.Name) and node.value.func.value.id == 'DEFINITIONS':
            definitions.extend(e.elts[0].value for e in node.value.args[0].elts)
    assert set(definitions) == {t['name'] for t in data['tools']}
    assert {r['tool'] for r in data['endpoints'] if r['tool']} == set(definitions)
    assert len({(r['method'], r['path']) for r in data['endpoints'] if r['path'].startswith('/api/v1')}) == 48
    assert not re.search(r'<(?:script|link|img)\b[^>]*(?:src|href)=["\']https?://', html), 'External dependency'
    assert 'fetch(' not in html and 'new EventSource' not in html, 'Document must not call live platform'
    print('PASS: 50 HTTP (48 business + 2 operations), 35 tools, pe27/ops24/mgr27; source and exports match; offline document.')


if __name__ == '__main__':
    verify()
