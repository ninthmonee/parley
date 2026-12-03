"""The web client only calls endpoints the API actually serves.

FastAPI publishes every route in its OpenAPI schema; this test reads the
front-end sources, extracts each ``/api/...`` address (and, for calls made
through ``api(path)`` / ``api(path, body)``, the HTTP method), and checks it
against that schema. A renamed or removed route then fails here instead of in
the browser.
"""

import re
import unittest
from pathlib import Path

from parley.main import app

WEB_SRC = Path(__file__).resolve().parents[2] / 'web' / 'src'

# '...', "..." or `...` literal that starts with /api/
LITERAL = r"""(?P<q>['"`])(?P<path>/api/[^'"`]*)(?P=q)"""
CONCAT = r"(?P<concat>\s*\+\s*[\w.$()\[\]]+)?"
API_CALL = re.compile(r"\bapi\(\s*" + LITERAL + CONCAT + r"\s*(?P<next>[,)])")
ANY = re.compile(LITERAL + CONCAT)


def _normalise(path, concat):
    path = re.sub(r'\$\{[^}]*\}', '{param}', path)
    if concat and not path.endswith('?'):
        path += '{param}'
    return path.split('?', 1)[0].rstrip('/') or path


def _pattern(openapi_path):
    return re.compile('^' + re.sub(r'\\\{[^}]*\\\}', '[^/]+', re.escape(openapi_path)) + '$')


def _client_calls():
    calls = {}
    for path in sorted(WEB_SRC.rglob('*')):
        if path.suffix not in ('.js', '.jsx'):
            continue
        text = path.read_text('utf-8')
        for match in ANY.finditer(text):
            url = _normalise(match['path'], match['concat'])
            if url == '/api':
                continue  # a bare prefix check (the phone app routes /api/ in-page), not an endpoint
            calls.setdefault(url, set()).add(None)
        for match in API_CALL.finditer(text):
            url = _normalise(match['path'], match['concat'])
            calls[url].add('post' if match['next'] == ',' else 'get')
    return calls


class WebContractTest(unittest.TestCase):
    def test_every_client_endpoint_exists_with_the_right_method(self):
        routes = [(_pattern(path), set(ops)) for path, ops in app.openapi()['paths'].items()]
        calls = _client_calls()
        self.assertGreater(len(calls), 30, 'expected to find the client endpoints')
        problems = []
        for url, methods in sorted(calls.items()):
            probe = url.replace('{param}', 'x')
            served = [ops for pattern, ops in routes if pattern.match(probe)]
            if not served:
                problems.append(f'{url}: no such route')
                continue
            available = set().union(*served)
            for method in methods - {None}:
                if method not in available:
                    problems.append(f'{url}: client uses {method.upper()}, server has {sorted(available)}')
        self.assertEqual(problems, [], '\n'.join(problems))
