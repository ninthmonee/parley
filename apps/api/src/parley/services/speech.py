"""Private speech recordings and deterministic speaking stats.

The browser records one clip for each voice turn.  The API stores it next to the
account's database so the learner can replay it, but it never sends the audio to
an LLM or a pronunciation service.  The stats below are text/timing estimates,
not phoneme-level pronunciation scoring.
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import uuid
from pathlib import Path

from parley.core import config
from parley.core.context import current_user, user_dir
from parley.core.errors import ApiError
from parley.db.connection import connect, now

MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_TRANSCRIPT = 4000
_AUDIO_TYPES = {
    'audio/webm': '.webm',
    'audio/ogg': '.ogg',
    'audio/mp4': '.m4a',
    'audio/mpeg': '.mp3',
    'audio/wav': '.wav',
    'audio/x-wav': '.wav',
    'audio/aac': '.aac',
}
_FILLER_RE = re.compile(
    r"\b(?:um+|uh+|erm?|hmm+|you know|i mean|sort of|kind of)\b", re.IGNORECASE
)


def _speech_dir():
    user = current_user()
    return (user_dir(user) if user else config.DATA) / 'speech'


def _clamp_int(value, lo, hi, default=0):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _text(value, limit=MAX_TRANSCRIPT):
    return str(value or '').strip()[:limit]


def _normalise_mime(value):
    mime = _text(value, 80).lower().split(';', 1)[0]
    if mime not in _AUDIO_TYPES:
        raise ApiError('不支持的录音格式')
    return mime


def _decode_audio(value):
    if not isinstance(value, str) or not value.strip():
        raise ApiError('录音不能为空')
    try:
        audio = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ApiError('录音数据无效')
    if not audio:
        raise ApiError('录音不能为空')
    if len(audio) > MAX_AUDIO_BYTES:
        raise ApiError('录音太大，请控制在 8MB 以内')
    return audio


def speech_dir():
    """Public helper used by tests/tools without exposing a path in responses."""
    return _speech_dir()


def speech_view(row):
    if not row:
        return None
    return {
        'id': row['id'],
        'message_id': row['message_id'],
        'conversation_id': row['conversation_id'],
        'duration_ms': int(row['duration_ms'] or 0),
        'transcript': row['transcript'] or '',
        'words': int(row['words'] or 0),
        'wpm': round(float(row['wpm'] or 0), 1),
        'pauses': int(row['pauses'] or 0),
        'fillers': int(row['fillers'] or 0),
        'created_at': row['created_at'],
        'audio_url': f"/api/speech/{row['id']}/audio",
    }


def save_speech(message_id, payload):
    payload = payload if isinstance(payload, dict) else {}
    mime = _normalise_mime(payload.get('mime') or 'audio/webm')
    audio = _decode_audio(payload.get('audio_base64'))
    duration_ms = _clamp_int(payload.get('duration_ms'), 300, 600000, 0)
    if not duration_ms:
        raise ApiError('录音时长无效')
    transcript = _text(payload.get('transcript'))
    words = len(re.findall(r"[A-Za-z']+", transcript))
    wpm = round(words * 60000 / duration_ms, 1) if duration_ms and words else 0
    wpm = max(0, min(400, wpm))
    pauses = _clamp_int(payload.get('pauses'), 0, 200, 0)
    fillers = len(_FILLER_RE.findall(transcript))

    with connect() as db:
        message = db.execute(
            'SELECT id, role, conversation_id FROM messages WHERE id=?',
            (int(message_id or 0),),
        ).fetchone()
        if not message or message['role'] != 'user':
            raise ApiError('消息不存在', 404)
        conversation_id = message['conversation_id']
        old = db.execute(
            'SELECT audio_path FROM speech_attempts WHERE message_id=?', (message_id,)
        ).fetchone()
        folder = _speech_dir()
        folder.mkdir(parents=True, exist_ok=True)
        filename = uuid.uuid4().hex + _AUDIO_TYPES[mime]
        path = folder / filename
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_bytes(audio)
        os.replace(tmp, path)
        created_at = now()
        try:
            db.execute(
                '''INSERT OR REPLACE INTO speech_attempts(
                     message_id, conversation_id, audio_path, mime, duration_ms,
                     transcript, words, wpm, pauses, fillers, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (message_id, conversation_id, filename, mime, duration_ms, transcript,
                 words, wpm, pauses, fillers, created_at),
            )
        except Exception:
            path.unlink(missing_ok=True)
            raise
        if old and old['audio_path'] and old['audio_path'] != filename:
            (folder / old['audio_path']).unlink(missing_ok=True)
        row = db.execute(
            'SELECT * FROM speech_attempts WHERE message_id=?', (message_id,)
        ).fetchone()
        return speech_view(row)


def audio_file(speech_id):
    with connect() as db:
        row = db.execute(
            'SELECT * FROM speech_attempts WHERE id=?', (int(speech_id or 0),)
        ).fetchone()
    if not row:
        raise ApiError('录音不存在', 404)
    folder = _speech_dir().resolve()
    path = (folder / row['audio_path']).resolve()
    if folder not in path.parents or not path.is_file():
        raise ApiError('录音不存在', 404)
    return path, row['mime']
