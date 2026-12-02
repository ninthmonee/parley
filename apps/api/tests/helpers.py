"""Shared fixtures for the Parley API test suite."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from parley.core import config
from parley.core.config import configure_runtime
from parley.core.context import set_user
from parley.core.settings import load_config
from parley.db import connection
from parley.main import app
from parley.services import auth, conversations, scenarios
from parley.web import static as web_static

SERVER = 'http://127.0.0.1'
DEFAULT_STATIC = Path(__file__).resolve().parents[3] / 'apps' / 'web' / 'dist'


def reset_runtime(data_dir, static=None):
    """Point storage at a fresh folder and clear every module-level cache."""
    configure_runtime(data_dir=str(data_dir), static=str(static or DEFAULT_STATIC))
    connection.reset_ready()
    scenarios.GENERATION_JOBS.clear()
    conversations.FINISHING.clear()
    web_static.reset_cache()


def make_user(username='tester', password='secret123', display_name=''):
    user = auth.create_user(username, password, display_name)
    return user, auth.new_session(user)


def client_for(token=None):
    client = TestClient(app, base_url=SERVER)
    if token:
        client.cookies.set(config.SESSION_COOKIE, token)
    return client


def parse_sse(raw):
    return [json.loads(chunk[5:]) for chunk in raw.split('\n\n') if chunk.startswith('data:')]


def cookie_token(response):
    """Read the session token from a ``Set-Cookie`` header."""
    value = response.headers.get('set-cookie', '')
    for part in value.split(';'):
        part = part.strip()
        if part.startswith(config.SESSION_COOKIE + '='):
            return part.split('=', 1)[1]
    return None


class ApiTestCase(unittest.TestCase):
    """One temporary data folder per test, grouped under one per test class."""

    @classmethod
    def setUpClass(cls):
        cls.class_dir = Path(tempfile.mkdtemp(prefix='parley-tests-'))

    @classmethod
    def tearDownClass(cls):
        set_user(None)
        shutil.rmtree(cls.class_dir, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=self.class_dir))
        reset_runtime(self.tmp)
        self.user, self.token = make_user()
        self.client = client_for(self.token)
        self.addCleanup(self.client.close)
        self.addCleanup(set_user, None)

    # -- context helpers -------------------------------------------------

    def activate(self):
        """Install the signed-in user for direct service-layer calls."""
        set_user(self.user)
        return self.user

    def connect(self):
        return connection.connect()

    # -- HTTP helpers ----------------------------------------------------

    def get(self, path, **kwargs):
        return self.client.get(path, **kwargs)

    def post(self, path, body=None, **kwargs):
        return self.client.post(path, json={} if body is None else body, **kwargs)

    def today(self):
        data = self.get('/api/today').json()
        if not data.get('scenarios'):
            self.post('/api/today/generate', {})
            data = self.get('/api/today').json()
        return data

    def new_conversation(self, difficulty=None):
        scenario = self.today()['scenarios'][0]
        body = {'scenario_id': scenario['id']}
        if difficulty is not None:
            body['difficulty'] = difficulty
        return self.post('/api/conversations', body).json()['id']

    # -- direct storage helpers -----------------------------------------

    def add_user_message(self, cid, text, when=None):
        self.activate()
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                (cid, text, when or connection.now()),
            )
            return cur.lastrowid

    def message_count(self, cid):
        self.activate()
        with self.connect() as db:
            return db.execute(
                'SELECT COUNT(*) FROM messages WHERE conversation_id=?', (cid,)
            ).fetchone()[0]

    def finish_with_line(self, cid, line="I am agree, but the testing don't finish yet."):
        self.add_user_message(cid, line)
        return self.post(f'/api/conversations/{cid}/finish', {}).json()

    # -- conversation stream --------------------------------------------

    def say(self, cid, text):
        """Consume the service event generator (same contract as the SSE route)."""
        self.activate()
        return list(conversations.prepare_stream(cid, text))

    def save_expression(self, conv):
        expression = next(i for i in conv['items'] if i['kind'] == 'expression')
        out = self.post(f"/api/items/{expression['id']}", {'saved': True}).json()
        self.assertTrue(out['saved'])
        return expression

    def config(self):
        self.activate()
        return load_config()
