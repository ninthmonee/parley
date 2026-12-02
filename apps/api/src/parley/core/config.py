"""Repository, runtime data and static asset locations.

The public path names intentionally mirror the legacy ``parley.config`` module so
tests and tooling can switch the storage directory without restarting Python.
"""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]


def _data_root():
    return REPO_ROOT / 'data'


_configured_db = os.environ.get('PARLEY_DB')
_configured_data = os.environ.get('PARLEY_DATA_DIR')
if _configured_db:
    DB = Path(_configured_db)
    DATA = DB.parent
else:
    DATA = Path(_configured_data) if _configured_data else _data_root()
    DB = DATA / 'parley.sqlite3'

CONFIG = DATA / 'config.json'
ACCOUNTS = DATA / 'accounts.sqlite3'
USERS = DATA / 'users'
STATIC = Path(os.environ.get('PARLEY_STATIC_DIR') or REPO_ROOT / 'apps' / 'web' / 'dist')

SESSION_COOKIE = 'parley_session'

DEFAULT_CONFIG = {
    'provider': 'demo', 'base_url': '', 'api_key': '', 'model': 'demo', 'analysis_model': '',
    'extra': '', 'json_mode': True,
    'profile': {'name': '', 'job': '', 'city': '', 'goals': '', 'interests': ''},
    'level': 'B1', 'daily_work': 3, 'daily_life': 3,
    'plan_minutes': 20,
    'review_new_limit': 20, 'review_daily_limit': 50, 'fsrs_target_retention': 0.9,
    'budget_daily': 0, 'budget_monthly': 0, 'budget_alert_pct': 80, 'budget_hard_stop': False,
    'live_check': True, 'tts_auto': True, 'voice': '', 'rate': 1.0,
    'recording_retention_days': 0,
    'listening_mode': 'sometimes', 'listen_first': False, 'onboarded': False, 'onboarding_step': 0, 'brief_open': True,
    'barge_in': True,
    'theme': 'paper', 'theme_custom': {},
    'price_input': '', 'price_output': '',
    'tts_provider': 'deepseek', 'tts_base_url': 'https://api.deepseek.com', 'tts_api_key': '', 'tts_model': '',
    'tts_female': 'stella', 'tts_male': 'tide', 'tts_coach': 'stella', 'tts_tags': True, 'tts_default': 2,
    'asr_provider': 'browser', 'asr_base_url': '', 'asr_api_key': '', 'asr_model': '',
    'api_keys': {}, 'tts_api_keys': {}, 'asr_api_keys': {},
}

SECRETS = ('api_key', 'tts_api_key', 'asr_api_key')

# Keys are saved per service host, so switching service never sends one company's key to another,
# and switching back finds the old key again. api_key / tts_api_key hold the key for the current host.
KEY_STORES = {'api_key': ('api_keys', 'base_url'), 'tts_api_key': ('tts_api_keys', 'tts_base_url'),
              'asr_api_key': ('asr_api_keys', 'asr_base_url')}
KEY_MAPS = {store for store, _ in KEY_STORES.values()}

# How long voice recordings are kept (days); 0 keeps them until deleted.
RETENTION_CHOICES = (0, 7, 30, 90, 365)

# Settings every user on this computer shares (one API account); everything else is per user.
SHARED_KEYS = {
    'provider', 'base_url', 'api_key', 'model', 'analysis_model', 'extra', 'json_mode',
    'tts_provider', 'tts_base_url', 'tts_api_key', 'tts_model', 'tts_female', 'tts_male', 'tts_coach',
    'tts_tags', 'tts_default', 'api_keys', 'tts_api_keys',
    'asr_provider', 'asr_base_url', 'asr_api_key', 'asr_model', 'asr_api_keys',
}


def _snapshot():
    return {
        'REPO_ROOT': REPO_ROOT, 'DATA': DATA, 'DB': DB, 'CONFIG': CONFIG,
        'ACCOUNTS': ACCOUNTS, 'USERS': USERS, 'STATIC': STATIC,
    }


def configure_runtime(data_dir=None, db=None, static=None):
    """Point runtime storage at another folder, database or static build.

    Every service reads these paths through this module (rather than copying the
    values at import time), so switching is effective for the next request. The
    SQLite readiness and static-file caches are cleared as well.
    """
    global DATA, DB, CONFIG, ACCOUNTS, USERS, STATIC

    if data_dir is not None:
        DATA = Path(data_dir).expanduser()
    if db is not None:
        DB = Path(db).expanduser()
        if data_dir is None:
            DATA = DB.parent
    elif data_dir is not None:
        DB = DATA / 'parley.sqlite3'
    CONFIG = DATA / 'config.json'
    ACCOUNTS = DATA / 'accounts.sqlite3'
    USERS = DATA / 'users'
    if static is not None:
        STATIC = Path(static).expanduser()

    for hook in list(_RECONFIGURE_HOOKS):
        hook()
    return _snapshot()


_RECONFIGURE_HOOKS = []


def on_reconfigure(hook):
    """Register a cache-clearing callback run by ``configure_runtime``.

    Lower layers (db, web) register themselves so core never imports them.
    """
    if hook not in _RECONFIGURE_HOOKS:
        _RECONFIGURE_HOOKS.append(hook)
    return hook
