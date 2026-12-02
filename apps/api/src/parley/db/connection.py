"""SQLite connections, schema and migrations.

Connections are short-lived and opened per operation; SQLite itself serialises
writes. Schema creation is guarded so concurrent first requests cannot race.
"""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime

from parley.core import config
from parley.core.context import db_path


def today():
    return date.today()


def now():
    return datetime.now().isoformat(timespec='seconds')


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    db = sqlite3.connect(db_path(), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        with db:
            yield db
    finally:
        db.close()


_ready = set()
_ready_lock = threading.Lock()


def reset_ready():
    """Forget which databases have been initialised (after switching data dirs)."""
    with _ready_lock:
        _ready.clear()


def init_db():
    path = db_path()
    with _ready_lock:
        if path in _ready and path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS scenarios (
              id INTEGER PRIMARY KEY, day TEXT NOT NULL, category TEXT NOT NULL,
              data TEXT NOT NULL, custom INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS conversations (
              id INTEGER PRIMARY KEY, scenario_id INTEGER NOT NULL REFERENCES scenarios(id),
              day TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
              started_at TEXT NOT NULL, finished_at TEXT, summary TEXT,
              summary_upto INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS messages (
              id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
              role TEXT NOT NULL CHECK(role IN ('partner','user')), content TEXT NOT NULL,
              feedback TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS speech_attempts (
              id INTEGER PRIMARY KEY,
              message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
              conversation_id INTEGER NOT NULL REFERENCES conversations(id),
              audio_path TEXT NOT NULL, mime TEXT NOT NULL,
              duration_ms INTEGER NOT NULL DEFAULT 0, transcript TEXT,
              words INTEGER NOT NULL DEFAULT 0, wpm REAL NOT NULL DEFAULT 0,
              pauses INTEGER NOT NULL DEFAULT 0, fillers INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS debriefs (
              id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL UNIQUE REFERENCES conversations(id),
              data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS items (
              id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('mistake','expression')),
              entry_type TEXT NOT NULL DEFAULT 'sentence',
              conversation_id INTEGER REFERENCES conversations(id), data TEXT NOT NULL,
              error_type TEXT, saved INTEGER NOT NULL DEFAULT 1, deleted INTEGER NOT NULL DEFAULT 0,
              stage INTEGER NOT NULL DEFAULT 0, due TEXT NOT NULL, created_at TEXT NOT NULL,
              origin TEXT NOT NULL DEFAULT 'debrief',
              stability REAL NOT NULL DEFAULT 0, difficulty REAL NOT NULL DEFAULT 5,
              reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
              fsrs_state TEXT NOT NULL DEFAULT 'new', last_review TEXT,
              elapsed_days INTEGER NOT NULL DEFAULT 0, scheduled_days INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS reviews (
              id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
              result TEXT NOT NULL, reviewed_at TEXT NOT NULL, next_due TEXT NOT NULL,
              elapsed_days INTEGER NOT NULL DEFAULT 0, scheduled_days INTEGER NOT NULL DEFAULT 0,
              stability_before REAL, stability_after REAL,
              difficulty_before REAL, difficulty_after REAL,
              state_before TEXT, state_after TEXT);
            CREATE TABLE IF NOT EXISTS grammar_lessons (
              topic TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS grammar_sessions (
              id INTEGER PRIMARY KEY, topic TEXT NOT NULL, items TEXT NOT NULL, results TEXT NOT NULL DEFAULT '{}',
              score INTEGER, created_at TEXT NOT NULL, finished_at TEXT);
            CREATE TABLE IF NOT EXISTS lookups (
              key TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS series (
              id INTEGER PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS usage_events (
              id INTEGER PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'llm', task TEXT, conversation_id INTEGER,
              job_id TEXT,
              provider TEXT, model TEXT, prompt_tokens INTEGER NOT NULL DEFAULT 0,
              cached_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0,
              total_tokens INTEGER NOT NULL DEFAULT 0, chars INTEGER NOT NULL DEFAULT 0,
              cost REAL, priced INTEGER NOT NULL DEFAULT 1,
              estimated INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
              status TEXT NOT NULL DEFAULT 'ok', attempts INTEGER NOT NULL DEFAULT 1,
              created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS generation_jobs (
              id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, status TEXT NOT NULL,
              stage TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, message TEXT,
              error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              finished_at TEXT, created_count INTEGER NOT NULL DEFAULT 0,
              replace_requested INTEGER NOT NULL DEFAULT 0, result TEXT);
            CREATE INDEX IF NOT EXISTS messages_conv ON messages(conversation_id, id);
            CREATE INDEX IF NOT EXISTS speech_message ON speech_attempts(message_id);
            CREATE INDEX IF NOT EXISTS speech_conversation ON speech_attempts(conversation_id);
            CREATE INDEX IF NOT EXISTS items_due ON items(due);
            CREATE INDEX IF NOT EXISTS items_due_visible ON items(saved, deleted, due);
            CREATE INDEX IF NOT EXISTS items_visible_id ON items(deleted, id);
            CREATE INDEX IF NOT EXISTS items_kind_created ON items(kind, created_at);
            CREATE INDEX IF NOT EXISTS usage_events_created ON usage_events(created_at);
            CREATE INDEX IF NOT EXISTS usage_events_conv ON usage_events(conversation_id);
            CREATE INDEX IF NOT EXISTS usage_events_kind_created ON usage_events(kind, created_at);
            CREATE INDEX IF NOT EXISTS messages_created ON messages(created_at);
            CREATE INDEX IF NOT EXISTS reviews_at ON reviews(reviewed_at);
            CREATE INDEX IF NOT EXISTS reviews_item ON reviews(item_id, id);
            CREATE INDEX IF NOT EXISTS generation_jobs_user ON generation_jobs(user_id, status, updated_at);
            ''')
            for table, col, decl in (
                ('scenarios', 'series_id', 'INTEGER'), ('scenarios', 'episode_no', 'INTEGER'),
                ('scenarios', 'challenge', 'TEXT'), ('conversations', 'difficulty', 'INTEGER'),
                ('conversations', 'listening', 'INTEGER NOT NULL DEFAULT 0'), ('grammar_sessions', 'story', 'TEXT'),
                ('conversations', 'summary', 'TEXT'),
                ('conversations', 'summary_upto', 'INTEGER NOT NULL DEFAULT 0'),
                ('messages', 'translation', 'TEXT'), ('items', 'origin', "TEXT NOT NULL DEFAULT 'debrief'"),
                ('usage_events', 'kind', "TEXT NOT NULL DEFAULT 'llm'"),
                ('usage_events', 'chars', 'INTEGER NOT NULL DEFAULT 0'),
                ('usage_events', 'job_id', 'TEXT'),
                ('usage_events', 'latency_ms', 'INTEGER NOT NULL DEFAULT 0'),
                ('usage_events', 'status', "TEXT NOT NULL DEFAULT 'ok'"),
                ('usage_events', 'attempts', 'INTEGER NOT NULL DEFAULT 1'),
                ('items', 'entry_type', "TEXT NOT NULL DEFAULT 'sentence'"),
                ('items', 'stability', 'REAL NOT NULL DEFAULT 0'),
                ('items', 'difficulty', 'REAL NOT NULL DEFAULT 5'),
                ('items', 'reps', 'INTEGER NOT NULL DEFAULT 0'),
                ('items', 'lapses', 'INTEGER NOT NULL DEFAULT 0'),
                ('items', 'fsrs_state', "TEXT NOT NULL DEFAULT 'new'"),
                ('items', 'last_review', 'TEXT'),
                ('items', 'elapsed_days', 'INTEGER NOT NULL DEFAULT 0'),
                ('items', 'scheduled_days', 'INTEGER NOT NULL DEFAULT 0'),
                ('items', 'suspended', 'INTEGER NOT NULL DEFAULT 0'),
                ('reviews', 'elapsed_days', 'INTEGER NOT NULL DEFAULT 0'),
                ('reviews', 'scheduled_days', 'INTEGER NOT NULL DEFAULT 0'),
                ('reviews', 'stability_before', 'REAL'),
                ('reviews', 'stability_after', 'REAL'),
                ('reviews', 'difficulty_before', 'REAL'),
                ('reviews', 'difficulty_after', 'REAL'),
                ('reviews', 'state_before', 'TEXT'),
                ('reviews', 'state_after', 'TEXT'),
            ):
                if col not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {decl}')
            # Indexes that reference newly added columns must be created after
            # the additive migration above.
            db.execute(
                'CREATE INDEX IF NOT EXISTS items_type_due ON items(entry_type, saved, deleted, due)'
            )
            db.execute('CREATE INDEX IF NOT EXISTS usage_events_job ON usage_events(job_id)')
        _ready.add(path)


@contextmanager
def accounts():
    config.DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.ACCOUNTS, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL,
              pw_hash TEXT NOT NULL, salt TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (
              token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL);
            ''')
            yield db
    finally:
        db.close()
