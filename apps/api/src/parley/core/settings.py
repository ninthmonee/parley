"""Configuration files, public settings shape and per-host API keys."""
import json
import os
import re
import threading
from urllib.parse import urlparse

from parley.content import prompts
from parley.core import config
from parley.core.context import user_settings_path
from parley.core.errors import ApiError
from parley.providers import asr, llm, tts

# Environment variables that, when set, supply a key instead of the saved one,
# so a key can live in a password manager or shell profile rather than on disk.
ENV_KEYS = {'api_key': 'PARLEY_API_KEY', 'tts_api_key': 'PARLEY_TTS_API_KEY',
            'asr_api_key': 'PARLEY_ASR_API_KEY'}

TTS_DEFAULT_VERSION = 2  # bump when the default voice engine changes
CONFIG_LOCK = threading.RLock()


def read_json(path):
    try:
        return json.loads(path.read_text('utf-8')) if path and path.exists() else {}
    except ValueError:
        return {}


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), 'utf-8')
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def key_scope(url):
    """Which saved key goes with a service address: its host name."""
    return (urlparse(str(url or '')).hostname or '').lower()


def load_config():
    """Defaults, then the shared settings file, then (when signed in) this user's own settings.

    Keys set in the environment (``ENV_KEYS``) win over saved ones; they are
    used for calls but never written to disk.
    """
    cfg = _load_saved_config()
    for secret, variable in ENV_KEYS.items():
        env_key = os.environ.get(variable, '').strip()
        if env_key:
            cfg[secret] = env_key
    return cfg


def _load_saved_config():
    cfg = json.loads(json.dumps(config.DEFAULT_CONFIG))
    personal = user_settings_path()
    saved = read_json(config.CONFIG)
    if personal:
        saved = {**{k: v for k, v in saved.items() if k in config.SHARED_KEYS},
                 **{k: v for k, v in read_json(personal).items() if k not in config.SHARED_KEYS}}
    if not saved:
        return cfg
    profile = {**cfg['profile'], **(saved.get('profile') or {})}
    cfg.update(saved)
    cfg['profile'] = profile
    # Settings saved before DeepSeek became the default voice: move off the old browser default once.
    if saved.get('tts_default', 1) < TTS_DEFAULT_VERSION:
        if saved.get('tts_provider', 'browser') == 'browser':
            cfg.update({k: config.DEFAULT_CONFIG[k] for k in (
                'tts_provider', 'tts_base_url', 'tts_model', 'tts_female', 'tts_male', 'tts_coach')})
        cfg['tts_default'] = TTS_DEFAULT_VERSION
    for secret, (store, url_key) in config.KEY_STORES.items():
        keys = saved.get(store)
        if not isinstance(keys, dict):
            # Settings saved before keys were kept per host: the one key belongs to the address it was saved with.
            keys = {}
            legacy = str(saved.get(secret) or '').strip()
            if legacy:
                keys[key_scope(saved.get(url_key) or config.DEFAULT_CONFIG.get(url_key))] = legacy
        cfg[store] = {str(k): str(v) for k, v in keys.items() if v}
        cfg[secret] = cfg[store].get(key_scope(cfg.get(url_key)), '')
    return cfg


def save_config(cfg):
    cfg = {k: v for k, v in cfg.items() if k not in config.SECRETS}  # keys live only in the per-host maps
    personal = user_settings_path()
    if not personal:
        return write_json(config.CONFIG, cfg)
    shared = read_json(config.CONFIG)
    shared.update({k: v for k, v in cfg.items() if k in config.SHARED_KEYS})
    for name in config.SECRETS:
        shared.pop(name, None)
    write_json(config.CONFIG, shared)
    write_json(personal, {k: v for k, v in cfg.items() if k not in config.SHARED_KEYS})


def tts_ready(cfg):
    """True when the chosen AI voice can actually be called (otherwise the page falls back to the browser voice)."""
    if cfg.get('tts_provider') == 'browser':
        return False
    try:
        tts._key(cfg)
        return True
    except tts.TTSError:
        return False


def tags_active(cfg):
    model = (cfg.get('tts_model') or '').lower()
    return cfg.get('tts_provider') == 'elevenlabs' and bool(cfg.get('tts_tags')) and (
        'v3' in model or 'v4' in model)


def public_config(cfg):
    out = {k: v for k, v in cfg.items() if k not in config.SECRETS and k not in config.KEY_MAPS}
    for name in config.SECRETS:
        key = cfg.get(name) or ''
        out[name + '_set'] = bool(key)
        out[name + '_hint'] = (key[:3] + '…' + key[-4:]) if len(key) > 10 else ('已填写' if key else '')
        out[name + '_from_env'] = bool(os.environ.get(ENV_KEYS[name], '').strip())
    out['presets'] = llm.PRESETS
    out['tts_presets'] = tts.PRESETS
    out['asr_presets'] = asr.PRESETS
    out['asr_ready'] = asr.enabled(cfg) and bool(cfg.get('asr_api_key'))
    out['tts_tags_active'] = tags_active(cfg)
    out['tts_ready'] = tts_ready(cfg)
    out['error_types'] = prompts.ERROR_TYPES
    return out


def update_config(data):
    """Apply one settings POST, including per-host secrets, and return the public config."""
    with CONFIG_LOCK:
        cfg = load_config()
        allowed = set(config.DEFAULT_CONFIG) - {'profile'} - set(config.SECRETS) - config.KEY_MAPS
        for k, v in data.items():
            if k == 'profile' and isinstance(v, dict):
                cfg['profile'].update({
                    pk: str(pv)[:300] for pk, pv in v.items() if pk in config.DEFAULT_CONFIG['profile']
                })
            elif k == 'theme_custom' and isinstance(v, dict):
                cfg[k] = v
            elif k in allowed:
                cfg[k] = v
        if cfg['provider'] not in llm.PRESETS:
            raise ApiError('未知的服务商')
        if cfg['tts_provider'] not in tts.PRESETS:
            raise ApiError('未知的语音服务')
        if cfg.get('asr_provider') not in asr.PRESETS:
            raise ApiError('未知的语音识别服务')
        if 'asr_provider' in data:
            # Switching service: take its address and model, so the key below is
            # looked up for that company and never sent to the previous one.
            preset = asr.PRESETS[cfg['asr_provider']]
            if 'asr_base_url' not in data:
                cfg['asr_base_url'] = preset['base_url']
            if 'asr_model' not in data:
                cfg['asr_model'] = preset['model']
        # A key typed in now belongs to the address being saved with it; the current key is the one
        # saved for the current address (so a changed service never inherits another company's key).
        for secret, (store, url_key) in config.KEY_STORES.items():
            scope = key_scope(cfg.get(url_key))
            keys = dict(cfg.get(store) or {})
            new = data.get(secret)
            if isinstance(new, str) and new.strip():
                keys[scope] = new.strip()
            if data.get('clear_' + secret):
                keys.pop(scope, None)
            cfg[store] = keys
            cfg[secret] = keys.get(scope, '')
        try:
            cfg['rate'] = max(0.6, min(1.4, float(cfg.get('rate') or 1)))
        except (TypeError, ValueError):
            cfg['rate'] = 1.0
        for k in ('price_input', 'price_output'):
            raw = str(cfg.get(k) or '').strip()
            if not raw:
                cfg[k] = ''
                continue
            try:
                cfg[k] = max(0.0, float(raw))
            except (TypeError, ValueError):
                cfg[k] = ''
        if cfg.get('listening_mode') not in ('off', 'sometimes', 'always'):
            cfg['listening_mode'] = 'sometimes'
        if cfg.get('level') not in prompts.LEVELS:
            cfg['level'] = 'B1'
        if cfg.get('theme') not in ('paper', 'warm', 'ink', 'contrast', 'system', 'custom'):
            cfg['theme'] = 'paper'
        for k in ('daily_work', 'daily_life'):
            try:
                cfg[k] = max(0, min(5, int(cfg[k])))
            except (TypeError, ValueError):
                cfg[k] = 3
        try:
            cfg['plan_minutes'] = int(cfg.get('plan_minutes') or 20)
        except (TypeError, ValueError):
            cfg['plan_minutes'] = 20
        if cfg['plan_minutes'] not in (10, 20, 30):
            cfg['plan_minutes'] = 20
        for key, default in (('review_new_limit', 20), ('review_daily_limit', 50)):
            try:
                cfg[key] = max(0, min(500, int(cfg.get(key, default))))
            except (TypeError, ValueError):
                cfg[key] = default
        try:
            cfg['fsrs_target_retention'] = max(
                0.75, min(0.97, float(cfg.get('fsrs_target_retention', 0.9)))
            )
        except (TypeError, ValueError):
            cfg['fsrs_target_retention'] = 0.9
        cfg['budget_hard_stop'] = bool(cfg.get('budget_hard_stop'))
        try:
            days = int(cfg.get('recording_retention_days') or 0)
        except (TypeError, ValueError):
            days = 0
        cfg['recording_retention_days'] = days if days in config.RETENTION_CHOICES else 0
        for key in ('budget_daily', 'budget_monthly'):
            raw = str(cfg.get(key) or '').strip()
            if not raw:
                cfg[key] = 0
                continue
            try:
                cfg[key] = max(0.0, round(float(raw), 2))
            except (TypeError, ValueError):
                cfg[key] = 0
        try:
            cfg['budget_alert_pct'] = max(50, min(100, int(cfg.get('budget_alert_pct', 80))))
        except (TypeError, ValueError):
            cfg['budget_alert_pct'] = 80
        if cfg['daily_work'] + cfg['daily_life'] == 0:
            cfg['daily_work'] = 1
        if (cfg.get('extra') or '').strip():
            try:
                if not isinstance(json.loads(cfg['extra']), dict):
                    raise ValueError
            except ValueError:
                raise ApiError('“额外请求参数”必须是 JSON 对象，例如 {"thinking": {"type": "disabled"}}')
        save_config(cfg)
        return public_config(load_config())  # re-read so environment keys show


def test_connection(cfg):
    text = llm.complete(
        cfg, [{'role': 'user', 'content': 'Reply with exactly: Ready.'}],
        temperature=0, task='test', timeout=40,
    )
    return {'ok': True, 'reply': text.strip()[:200], 'model': cfg.get('model')}
