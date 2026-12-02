"""Per-request user context and user-scoped storage helpers.

Each request runs on its own thread (or async context); the signed-in user lives
in a context variable so helper threads started with ``contextvars.copy_context()``
(parallel scenario generation) see the same user. With no user set, scripts and
tests use the single legacy database and config.
"""
import contextvars
import threading
from pathlib import Path

from parley.core import config

_current_user = contextvars.ContextVar('parley_user', default=None)

GEN_LOCKS = {}
GEN_LOCKS_GUARD = threading.Lock()


def current_user():
    return _current_user.get()


def set_user(user):
    token = _current_user.set(user)
    if user:
        # The database itself is created lazily by db.connection.connect().
        user_dir(user).mkdir(mode=0o700, parents=True, exist_ok=True)
    return token


def reset_user(token):
    """Restore the previous user context after a request finishes."""
    _current_user.reset(token)


def user_dir(user):
    return config.USERS / str(user['id'])


def db_path():
    user = current_user()
    return user_dir(user) / 'parley.sqlite3' if user else config.DB


def user_settings_path():
    user = current_user()
    return user_dir(user) / 'settings.json' if user else None


def gen_lock():
    user = current_user()
    with GEN_LOCKS_GUARD:
        return GEN_LOCKS.setdefault(user['id'] if user else 0, threading.Lock())
