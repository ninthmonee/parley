"""Accounts, sign-in sessions and first-run legacy-data adoption."""
import hmac
import secrets
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from parley.core import config
from parley.core.context import user_dir
from parley.core.errors import ApiError
from parley.core.security import (
    SESSION_DAYS, USERNAME_RE, hash_password, public_user,
)
from parley.core.settings import read_json, write_json
from parley.db.connection import accounts, now

PRACTICE_TABLES = ('scenarios', 'conversations', 'messages', 'items', 'grammar_lessons', 'series')


def _has_practice_data(path):
    if not path.exists():
        return False
    db = sqlite3.connect(path, timeout=10)
    try:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return any(
            table in tables and db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
            for table in PRACTICE_TABLES
        )
    finally:
        db.close()


def adopt_legacy_data(user):
    """The first account takes over practice data saved before accounts existed."""
    target = user_dir(user) / 'parley.sqlite3'
    moved = False
    has_practice = _has_practice_data(config.DB)
    if config.DB.exists() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ('', '-wal', '-shm'):
            src = Path(str(config.DB) + suffix)
            if src.exists():
                shutil.move(str(src), str(target) + suffix)
        moved = has_practice
    legacy = read_json(config.CONFIG)
    mine = {k: v for k, v in legacy.items() if k not in config.SHARED_KEYS}
    if any(value not in ('', None, [], {}) for value in mine.values()):
        write_json(user_dir(user) / 'settings.json', mine)
        moved = True
    return moved


def create_user(username, password, display_name=''):
    username = (username or '').strip()
    if not USERNAME_RE.fullmatch(username):
        raise ApiError('用户名需要 2–32 个字符，可以用字母、数字、中文、下划线、点和横线')
    if len(password or '') < 6:
        raise ApiError('密码至少 6 位')
    salt = secrets.token_hex(16)
    with accounts() as db:
        first = db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0
        try:
            cur = db.execute(
                'INSERT INTO users(username, display_name, pw_hash, salt, created_at) VALUES (?,?,?,?,?)',
                (username, (display_name or '').strip()[:40] or username,
                 hash_password(password, salt), salt, now()),
            )
        except sqlite3.IntegrityError:
            raise ApiError('这个用户名已经有人用了')
        user = public_user(db.execute('SELECT * FROM users WHERE id=?', (cur.lastrowid,)).fetchone())
    user['migrated'] = adopt_legacy_data(user) if first else False
    return user


def check_login(username, password):
    with accounts() as db:
        row = db.execute(
            'SELECT * FROM users WHERE username=?', ((username or '').strip(),)
        ).fetchone()
    if not row or not hmac.compare_digest(row['pw_hash'], hash_password(password or '', row['salt'])):
        raise ApiError('用户名或密码不对', 401)
    return public_user(row)


def new_session(user):
    token = secrets.token_urlsafe(32)
    with accounts() as db:
        db.execute(
            'INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)',
            (token, user['id'], now()),
        )
    return token


def session_user(token):
    if not token:
        return None
    oldest = (datetime.now() - timedelta(days=SESSION_DAYS)).isoformat(timespec='seconds')
    with accounts() as db:
        row = db.execute(
            '''SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token=? AND s.created_at>=?''', (token, oldest),
        ).fetchone()
    return public_user(row) if row else None


def end_session(token):
    with accounts() as db:
        db.execute('DELETE FROM sessions WHERE token=?', (token,))


def prune_sessions():
    """Delete sign-in sessions that have expired; returns how many were removed."""
    oldest = (datetime.now() - timedelta(days=SESSION_DAYS)).isoformat(timespec='seconds')
    with accounts() as db:
        return db.execute('DELETE FROM sessions WHERE created_at<?', (oldest,)).rowcount


def has_users():
    with accounts() as db:
        return db.execute('SELECT COUNT(*) FROM users').fetchone()[0] > 0
