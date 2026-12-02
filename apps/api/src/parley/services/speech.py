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

from datetime import datetime, timedelta

from parley.core import config
from parley.core.context import current_user, reset_user, set_user, user_dir
from parley.core.errors import ApiError
from parley.core.observability import fields, log
from parley.core.settings import load_config
from parley.providers import asr
from parley.db.connection import accounts, connect, now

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
        # Stats stay after the audio is deleted (trends use them); playback does not.
        'audio_url': f"/api/speech/{row['id']}/audio" if row['audio_path'] else None,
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
        view = speech_view(row)
    purge_expired()
    return view


def audio_file(speech_id):
    with connect() as db:
        row = db.execute(
            'SELECT * FROM speech_attempts WHERE id=?', (int(speech_id or 0),)
        ).fetchone()
    if not row:
        raise ApiError('录音不存在', 404)
    if not row['audio_path']:
        raise ApiError('这条录音已删除', 404)
    folder = _speech_dir().resolve()
    path = (folder / row['audio_path']).resolve()
    if folder not in path.parents or not path.is_file():
        raise ApiError('录音不存在', 404)
    return path, row['mime']


# -- retention and deletion -------------------------------------------------
# Deleting a recording removes the audio file and clears ``audio_path``; the
# row and its speaking stats (words, wpm, pauses) stay for progress trends.

def _remove_audio(db, rows):
    folder = _speech_dir().resolve()
    removed = 0
    for row in rows:
        if row['audio_path']:
            path = (folder / row['audio_path']).resolve()
            if folder in path.parents:
                path.unlink(missing_ok=True)
                removed += 1
        db.execute("UPDATE speech_attempts SET audio_path='' WHERE id=?", (row['id'],))
    return removed


def recordings_summary():
    cfg = load_config()
    folder = _speech_dir()
    with connect() as db:
        rows = db.execute(
            "SELECT audio_path FROM speech_attempts WHERE audio_path<>''"
        ).fetchall()
    size = 0
    for row in rows:
        try:
            size += (folder / row['audio_path']).stat().st_size
        except OSError:
            pass
    return {'count': len(rows), 'bytes': size,
            'retention_days': int(cfg.get('recording_retention_days') or 0)}


def delete_recording(speech_id):
    with connect() as db:
        row = db.execute(
            'SELECT id, audio_path FROM speech_attempts WHERE id=?', (int(speech_id or 0),)
        ).fetchone()
        if not row:
            raise ApiError('录音不存在', 404)
        _remove_audio(db, [row])
    return {'deleted': True}


def clear_recordings():
    """Delete every recording of this account, including stray files on disk."""
    with connect() as db:
        rows = db.execute(
            "SELECT id, audio_path FROM speech_attempts WHERE audio_path<>''"
        ).fetchall()
        removed = _remove_audio(db, rows)
    folder = _speech_dir()
    if folder.is_dir():
        for path in folder.iterdir():  # files left by an interrupted upload
            if path.is_file() and path.suffix in {*_AUDIO_TYPES.values(), '.tmp'}:
                path.unlink(missing_ok=True)
    return {'deleted': removed}


def purge_expired(retention_days=None):
    """Delete recordings older than the account's retention setting."""
    if retention_days is None:
        retention_days = int(load_config().get('recording_retention_days') or 0)
    if retention_days <= 0:
        return 0
    cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec='seconds')
    with connect() as db:
        rows = db.execute(
            "SELECT id, audio_path FROM speech_attempts WHERE audio_path<>'' AND created_at<?",
            (cutoff,),
        ).fetchall()
        return _remove_audio(db, rows)


def purge_all_accounts():
    """Apply every account's retention setting (run at startup)."""
    with accounts() as db:
        users = [dict(row) for row in db.execute('SELECT id, username FROM users')]
    total = 0
    for user in users:
        token = set_user(user)
        try:
            if (user_dir(user) / 'parley.sqlite3').exists():
                total += purge_expired()
        except Exception:
            log.exception('recording purge failed ' + fields(user=user['id']))
        finally:
            reset_user(token)
    if total:
        log.info('recordings purged ' + fields(count=total))
    return total


# -- speech recognition ----------------------------------------------------

def transcribe(payload):
    """Text of one recorded turn via the configured transcription service.

    Used instead of the browser's recognition when ``asr_provider`` is set.
    The call is recorded as task ``asr`` (kind llm, unpriced unless the model
    has a price) so it shows in the usage page and counts against no budget
    it has no price for.
    """
    from parley.services.usage import record_usage

    payload = payload if isinstance(payload, dict) else {}
    mime = _normalise_mime(payload.get('mime') or 'audio/webm')
    audio = _decode_audio(payload.get('audio_base64'))
    cfg = load_config()
    status, latency = 'ok', 0
    try:
        text, latency = asr.transcribe(cfg, audio, mime)
    except asr.ASRBudgetExceeded:
        status = None  # refused before calling anyone: nothing to record
        raise
    except asr.ASRError:
        status = 'error'
        raise
    finally:
        if status and asr.enabled(cfg):
            record_usage({'kind': 'llm', 'task': 'asr', 'provider': cfg.get('asr_provider'),
                          'model': asr.model_name(cfg), 'latency_ms': latency, 'status': status,
                          'estimated': True})
    if not text:
        raise ApiError('没有听清，请再说一次。', 422)
    return {'text': text}
