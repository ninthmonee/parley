"""Speech synthesis with the per-user cache and usage attribution."""
from parley.core import config
from parley.core.errors import ApiError
from parley.core.settings import load_config
from parley.db.connection import connect
from parley.providers import tts
from parley.services.catalog import speaker_for
from parley.services.usage import record_usage


def _body_text(data, key, limit=1500):
    value = data.get(key, '')
    if not isinstance(value, str):
        raise ApiError(f'{key} 必须是文本')
    value = value.strip()
    if not value:
        raise ApiError(f'{key} 不能为空')
    return value[:limit]


def synthesize(data, preview=False):
    """Return (audio bytes, mime type, conversation id or None)."""
    cfg = load_config()
    text = _body_text(data, 'text', 1500)
    cid = None
    if preview:
        gender = 'male' if data.get('gender') == 'male' else 'female'
        speaker = {
            'kind': 'partner', 'name': 'preview-' + gender, 'gender': gender,
            'role': 'a colleague', 'voice': 'Friendly, natural, mid-30s.',
        }
    elif data.get('conversation_id'):
        try:
            cid = int(data['conversation_id'])
        except (TypeError, ValueError):
            raise ApiError('conversation_id 不对')
        with connect() as db:
            speaker = speaker_for(db, cid)
    else:
        speaker = {'kind': 'coach'}
    try:
        with tts.capture_usage(lambda event: record_usage(event, cid)):
            audio, mime = tts.cached(cfg, text, speaker, config.DATA / 'tts-cache')
    except tts.TTSError as err:
        raise ApiError(str(err), 502)
    return audio, mime, cid


def list_voices(cfg=None):
    try:
        return tts.list_voices(cfg or load_config())
    except tts.TTSError as err:
        raise ApiError(str(err), 502)
