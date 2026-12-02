"""SQLite connections, schema and migrations.

Connections are short-lived and opened per operation; SQLite itself serialises
writes. Databases run in WAL mode so reads never wait for a writer. The schema
lives in ``db.migrations`` and is upgraded once per database per process.
"""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime

from parley.core import config
from parley.core.context import db_path
from parley.db import migrations


def today():
    return date.today()


def now():
    return datetime.now().isoformat(timespec='seconds')


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    init_db()
    db = _open(db_path())
    try:
        with db:
            yield db
    finally:
        db.close()


_ready = set()
_ready_lock = threading.Lock()


@config.on_reconfigure
def reset_ready():
    """Forget which databases have been initialised (after switching data dirs)."""
    with _ready_lock:
        _ready.clear()


def _open(path, **kwargs):
    db = sqlite3.connect(path, timeout=10, **kwargs)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    # Under WAL, NORMAL sync stays crash-safe and skips an fsync per commit.
    db.execute('PRAGMA synchronous = NORMAL')
    return db


def init_db():
    """Create or upgrade the active account database (see ``db.migrations``)."""
    path = db_path()
    with _ready_lock:
        if path in _ready and path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        db = _open(path, isolation_level=None)
        try:
            # Persistent: readers no longer wait while a writer commits.
            db.execute('PRAGMA journal_mode = WAL')
            migrations.migrate(db)
        finally:
            db.close()
        _ready.add(path)


@contextmanager
def accounts():
    config.DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(config.ACCOUNTS, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode = WAL')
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
