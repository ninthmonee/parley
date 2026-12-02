"""Cost guardrails, backup restore and old-database migration regressions."""

import sqlite3
from pathlib import Path

from parley.core.context import db_path
from parley.db import connection
from parley.db.connection import connect, now, today

from helpers import ApiTestCase


class CostBudgetTest(ApiTestCase):
    def add_usage(self, cost, when=None):
        self.activate()
        with connect() as db:
            db.execute(
                '''INSERT INTO usage_events(kind, task, provider, model, total_tokens, cost, priced,
                   estimated, latency_ms, status, attempts, created_at)
                   VALUES ('llm','roleplay','test','m',100,?,1,0,20,'ok',1,?)''',
                (cost, when or now()),
            )

    def test_budget_summary_and_alert(self):
        self.add_usage(3.2)
        self.add_usage(1.1)
        self.post('/api/settings', {'budget_daily': 5, 'budget_monthly': 20, 'budget_alert_pct': 80})
        budget = self.get('/api/usage/summary?days=7').json()['budget']
        self.assertTrue(budget['configured'])
        self.assertAlmostEqual(budget['daily_spend'], 4.3, places=2)
        self.assertAlmostEqual(budget['monthly_spend'], 4.3, places=2)
        self.assertEqual(budget['daily_pct'], 86.0)
        self.assertTrue(budget['daily_alert'])
        self.assertFalse(budget['daily_over'])
        self.assertGreater(budget['projected_month'], 4.3)

    def test_budget_disabled_by_default(self):
        budget = self.get('/api/usage/summary').json()['budget']
        self.assertFalse(budget['configured'])
        self.assertIsNone(budget['daily_pct'])


class BackupRestoreTest(ApiTestCase):
    def save_word(self, word):
        return self.post('/api/items', {
            'entry_type': 'word', 'saved': True,
            'data': {'headword': word, 'meaning_zh': '测试', 'context': 'a test line'},
        }).json()

    def test_backup_can_be_restored(self):
        self.save_word('alpha')
        snapshot = self.get('/api/backup').content
        self.assertGreater(len(snapshot), 512)
        self.save_word('beta')
        self.assertEqual(self.get('/api/items').json()['total'], 2)

        restored = self.client.post(
            '/api/backup/restore', content=snapshot,
            headers={'Content-Type': 'application/octet-stream'},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertTrue(restored.json()['restored'])
        items = self.get('/api/items').json()
        self.assertEqual(items['total'], 1)
        self.assertEqual(items['items'][0]['data']['headword'], 'alpha')
        self.assertTrue(Path(restored.json()['safety_backup']).exists())

    def test_backup_larger_than_normal_request_limit_can_be_restored(self):
        self.save_word('alpha')
        snapshot = self.get('/api/backup').content
        padded = self.tmp / 'padded.sqlite3'
        padded.write_bytes(snapshot)
        con = sqlite3.connect(padded)
        con.execute('CREATE TABLE padding (blob BLOB)')
        con.execute('INSERT INTO padding VALUES (randomblob(600000))')
        con.commit()
        con.close()
        body = padded.read_bytes()
        self.assertGreater(len(body), 500_000)
        restored = self.client.post(
            '/api/backup/restore', content=body,
            headers={'Content-Type': 'application/octet-stream'},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.get('/api/items').json()['total'], 1)

    def test_other_large_requests_are_still_rejected(self):
        response = self.client.post(
            '/api/items', content=b'x' * 300_000,
            headers={'Content-Type': 'application/json'},
        )
        self.assertEqual(response.status_code, 400)

    def test_invalid_backup_is_rejected(self):
        response = self.client.post(
            '/api/backup/restore', content=b'this is not sqlite',
            headers={'Content-Type': 'application/octet-stream'},
        )
        self.assertEqual(response.status_code, 400)

    def test_old_database_gets_additive_migration(self):
        self.activate()
        path = db_path()
        path.unlink(missing_ok=True)
        db = sqlite3.connect(path)
        try:
            db.executescript('''
                CREATE TABLE scenarios (id INTEGER PRIMARY KEY, day TEXT, category TEXT, data TEXT, custom INTEGER, created_at TEXT);
                CREATE TABLE conversations (id INTEGER PRIMARY KEY, scenario_id INTEGER, day TEXT, status TEXT, started_at TEXT, finished_at TEXT);
                CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation_id INTEGER, role TEXT, content TEXT, feedback TEXT, created_at TEXT);
                CREATE TABLE items (id INTEGER PRIMARY KEY, kind TEXT, conversation_id INTEGER, data TEXT, error_type TEXT,
                                    saved INTEGER, deleted INTEGER, stage INTEGER, due TEXT, created_at TEXT);
                CREATE TABLE reviews (id INTEGER PRIMARY KEY, item_id INTEGER, result TEXT, reviewed_at TEXT, next_due TEXT);
                INSERT INTO items(id, kind, conversation_id, data, saved, deleted, stage, due, created_at)
                VALUES (1, 'mistake', NULL, '{"original":"I am agree"}', 1, 0, 0, '2026-01-01', '2026-01-01T00:00:00');
            ''')
            db.commit()
        finally:
            db.close()

        connection.reset_ready()
        self.activate()
        with connect() as migrated:
            columns = {row['name'] for row in migrated.execute('PRAGMA table_info(items)')}
            self.assertIn('entry_type', columns)
            self.assertIn('stability', columns)
            self.assertIn('fsrs_state', columns)
            row = migrated.execute('SELECT data, entry_type, stability FROM items WHERE id=1').fetchone()
            self.assertEqual(row['data'], '{"original":"I am agree"}')
            self.assertEqual(row['entry_type'], 'sentence')
            self.assertEqual(float(row['stability']), 0.0)
