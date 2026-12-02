"""Schema migrations, WAL mode, notebook search and layer boundaries."""

import ast
import sqlite3
from pathlib import Path
from unittest import mock

from parley.core.context import db_path
from parley.db import connection, migrations

from helpers import ApiTestCase

PACKAGE = Path(__file__).resolve().parents[1] / 'src' / 'parley'


class MigrationTest(ApiTestCase):
    def open_raw(self):
        self.activate()
        connection.init_db()
        db = sqlite3.connect(db_path())
        self.addCleanup(db.close)
        return db

    def test_new_database_is_at_latest_version_in_wal_mode(self):
        db = self.open_raw()
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], migrations.LATEST)
        self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0].lower(), 'wal')

    def test_legacy_database_is_adopted_and_versioned(self):
        self.activate()
        path = db_path()
        path.unlink(missing_ok=True)
        legacy = sqlite3.connect(path)
        legacy.executescript('''
            CREATE TABLE items (id INTEGER PRIMARY KEY, kind TEXT, conversation_id INTEGER, data TEXT,
                                error_type TEXT, saved INTEGER, deleted INTEGER, stage INTEGER,
                                due TEXT, created_at TEXT);
            INSERT INTO items VALUES (7, 'mistake', NULL, '{"original": "I am agree"}', 'grammar',
                                      1, 0, 0, '2026-01-01', '2026-01-01T00:00:00');
        ''')
        legacy.commit()
        legacy.close()
        connection.reset_ready()

        db = self.open_raw()
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], migrations.LATEST)
        columns = {row[1] for row in db.execute('PRAGMA table_info(items)')}
        self.assertTrue({'entry_type', 'stability', 'suspended', 'origin'} <= columns)
        if migrations.fts5_trigram_available(db):
            hits = db.execute(
                "SELECT rowid FROM items_fts WHERE items_fts MATCH '\"am agr\"'"
            ).fetchall()
            self.assertEqual(hits, [(7,)])

    def test_failed_migration_rolls_back_and_keeps_previous_version(self):
        def broken(db):
            db.execute('CREATE TABLE half_done (x)')
            raise RuntimeError('boom')

        steps = migrations.MIGRATIONS + ((migrations.LATEST + 1, 'broken', broken),)
        db = self.open_raw()
        raw = sqlite3.connect(db_path(), isolation_level=None)
        self.addCleanup(raw.close)
        with mock.patch.object(migrations, 'MIGRATIONS', steps):
            with self.assertRaises(RuntimeError):
                migrations.migrate(raw)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], migrations.LATEST)
        self.assertIsNone(db.execute(
            "SELECT name FROM sqlite_master WHERE name='half_done'").fetchone())

    def test_migrations_are_numbered_in_order_without_gaps(self):
        numbers = [version for version, _name, _step in migrations.MIGRATIONS]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_running_migrations_again_changes_nothing(self):
        db = self.open_raw()
        raw = sqlite3.connect(db_path(), isolation_level=None)
        self.addCleanup(raw.close)
        self.assertEqual(migrations.migrate(raw), [])
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], migrations.LATEST)


class NotebookSearchTest(ApiTestCase):
    def save(self, data, entry_type='word'):
        return self.post('/api/items', {'entry_type': entry_type, 'saved': True, 'data': data}).json()

    def search(self, q):
        body = self.get('/api/items', params={'q': q}).json()
        return sorted(item['id'] for item in body['items'])

    def test_search_matches_values_substrings_and_short_chinese(self):
        negotiate = self.save({'headword': 'negotiate', 'meaning_zh': '谈判', 'context': 'We negotiate prices.'})
        weather = self.save({'headword': 'drizzle', 'meaning_zh': '毛毛雨', 'context': 'A light drizzle.'})
        self.assertEqual(self.search('GOTIA'), [negotiate['id']])
        self.assertEqual(self.search('谈判'), [negotiate['id']])
        self.assertEqual(self.search('毛毛雨'), [weather['id']])
        # JSON key names are not content and must not match every item.
        self.assertEqual(self.search('headword'), [])

    def test_search_follows_edits_and_escapes_wildcards(self):
        item = self.save({'headword': 'resilient', 'meaning_zh': '有韧性的'})
        self.assertEqual(self.search('%'), [])
        self.assertEqual(self.search('_'), [])
        self.activate()
        with self.connect() as db:
            db.execute('UPDATE items SET data=? WHERE id=?',
                       ('{"headword": "tenacious", "meaning_zh": "顽强的"}', item['id']))
        self.assertEqual(self.search('resilient'), [])
        self.assertEqual(self.search('tenac'), [item['id']])


def _imports(path):
    tree = ast.parse(path.read_text('utf-8'))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: resolve against this file's package
                package = path.relative_to(PACKAGE.parent).parent.parts
                base = '.'.join(package[:len(package) - node.level + 1])
                found.add(f'{base}.{node.module}' if node.module else base)
            elif node.module:
                found.add(node.module)
    return {name for name in found if name == 'parley' or name.startswith('parley.')}


# layer -> packages it must never import (see docs/ARCHITECTURE.md)
FORBIDDEN = {
    'api': ('parley.db', 'parley.providers', 'parley.content'),
    'services': ('parley.api',),
    'core': ('parley.api', 'parley.services', 'parley.db'),
    'db': ('parley.api', 'parley.services', 'parley.providers', 'parley.content'),
    # providers may read content (the offline demo provider serves canned text)
    'providers': ('parley.api', 'parley.services', 'parley.db'),
    'content': ('parley.api', 'parley.services', 'parley.db', 'parley.providers'),
}


class LayerBoundaryTest(ApiTestCase):
    def test_layers_only_depend_downwards(self):
        violations = []
        for layer, banned in FORBIDDEN.items():
            for path in sorted((PACKAGE / layer).rglob('*.py')):
                for name in _imports(path):
                    if any(name == b or name.startswith(b + '.') for b in banned):
                        violations.append(f'{path.relative_to(PACKAGE)} imports {name}')
        self.assertEqual(violations, [], '\n'.join(violations))

    def test_routes_do_not_open_database_connections(self):
        offenders = [
            str(path.relative_to(PACKAGE))
            for path in sorted((PACKAGE / 'api').rglob('*.py'))
            if 'connect(' in path.read_text('utf-8')
        ]
        self.assertEqual(offenders, [])


class SecretsTest(ApiTestCase):
    def test_environment_key_is_used_but_never_saved(self):
        import json
        import os
        from parley.core import config
        from parley.core.settings import load_config

        with mock.patch.dict(os.environ, {'PARLEY_API_KEY': 'sk-from-environment-1234'}):
            self.activate()
            self.assertEqual(load_config()['api_key'], 'sk-from-environment-1234')
            public = self.post('/api/settings', {'model': 'demo'}).json()
            self.assertTrue(public['api_key_from_env'])
            self.assertTrue(public['api_key_set'])
        self.assertNotIn('sk-from-environment', config.CONFIG.read_text('utf-8') if config.CONFIG.exists() else '')
        for path in config.USERS.rglob('*.json'):
            self.assertNotIn('sk-from-environment', path.read_text('utf-8'))
        self.activate()
        self.assertEqual(load_config()['api_key'], '')
        self.assertFalse(json.dumps(self.get('/api/settings').json()).count('sk-from-environment'))

    def test_settings_files_are_private(self):
        from parley.core import config
        self.post('/api/settings', {'model': 'demo'})
        for path in [config.CONFIG, *config.USERS.rglob('*.json')]:
            if path.exists():
                self.assertEqual(path.stat().st_mode & 0o077, 0, path)
