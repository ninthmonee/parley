"""Password hashing, public user shapes and session cookie helpers."""
import hashlib
import re
from http.cookies import SimpleCookie

from parley.core.config import SESSION_COOKIE

SESSION_DAYS = 90
USERNAME_RE = re.compile(r'[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32}')


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        'sha256', (password or '').encode('utf-8'), bytes.fromhex(salt), 240_000
    ).hex()


def public_user(row):
    return {'id': row['id'], 'username': row['username'], 'display_name': row['display_name']}


def session_token_from_cookie(cookie_header):
    if not cookie_header:
        return None
    try:
        jar = SimpleCookie(cookie_header)
    except Exception:
        return None
    return jar[SESSION_COOKIE].value if SESSION_COOKIE in jar else None


# Short alias mirroring the legacy handler helper.
session_token = session_token_from_cookie


def session_cookie_header(token=None, clear=False):
    if clear:
        return f'{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'
    return (f'{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; '
            f'Max-Age={SESSION_DAYS * 86400}')
