"""Conversation lifecycle, messages and streaming replies."""

import json
import contextvars
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from parley.core.errors import ApiError
from parley.core.context import set_user
from parley.core.settings import load_config
from parley.schemas.conversations import (ConversationCreate, HintRequest,
                                          LookupRequest, RetryRequest,
                                          SayRequest, SpeechUpload)
from parley.services import conversations, speech, usecases

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['conversations'])


@router.get('/api/conversations/{conversation_id}')
def get_conversation(conversation_id: int, user: dict = Depends(require_user)):
    return usecases.conversation_detail(conversation_id)


@router.post('/api/conversations')
def start_conversation(payload: Optional[ConversationCreate] = None, user: dict = Depends(require_user)):
    data = payload or ConversationCreate()
    return usecases.start_conversation(data.scenario_id, data.difficulty)


@router.post('/api/conversations/{conversation_id}/hint')
def hint(conversation_id: int, payload: Optional[HintRequest] = None, user: dict = Depends(require_user)):
    draft = ((payload.draft if payload else '') or '')[:600]
    with capture_usage(f'/api/conversations/{conversation_id}/hint'):
        return conversations.hint(load_config(), conversation_id, draft)


@router.post('/api/conversations/{conversation_id}/finish')
def finish(conversation_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/conversations/{conversation_id}/finish'):
        return conversations.request_finish(load_config(), conversation_id)


@router.post('/api/conversations/{conversation_id}/retry')
def retry(conversation_id: int, payload: Optional[RetryRequest] = None, user: dict = Depends(require_user)):
    difficulty = payload.difficulty if payload else None
    return conversations.retry(load_config(), conversation_id, difficulty)


@router.post('/api/messages/{message_id}/check')
def check_message(message_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/messages/{message_id}/check'):
        return conversations.check_message(load_config(), message_id)


@router.post('/api/messages/{message_id}/speech')
def upload_speech(message_id: int, payload: Optional[SpeechUpload] = None,
                  user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_none=True) if payload else {}
    return speech.save_speech(message_id, data)


@router.post('/api/asr')
def transcribe(payload: Optional[dict] = None, user: dict = Depends(require_user)):
    return speech.transcribe(payload or {})


@router.get('/api/recordings')
def recordings(user: dict = Depends(require_user)):
    return speech.recordings_summary()


@router.post('/api/recordings/clear')
def clear_recordings(user: dict = Depends(require_user)):
    return speech.clear_recordings()


@router.post('/api/speech/{speech_id}/delete')
def delete_recording(speech_id: int, user: dict = Depends(require_user)):
    return speech.delete_recording(speech_id)


@router.get('/api/speech/{speech_id}/audio')
def speech_audio(speech_id: int, user: dict = Depends(require_user)):
    path, mime = speech.audio_file(speech_id)
    return FileResponse(
        path, media_type=mime,
        headers={'Cache-Control': 'private, max-age=86400'},
    )


@router.post('/api/messages/{message_id}/translate')
def translate_message(message_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/messages/{message_id}/translate'):
        return conversations.translate_message(load_config(), message_id)


@router.post('/api/lookup')
def lookup(payload: Optional[LookupRequest] = None, user: dict = Depends(require_user)):
    data = payload or LookupRequest()
    with capture_usage('/api/lookup'):
        return conversations.lookup(load_config(), data.text or '', data.context or '')


@router.post('/api/conversations/{conversation_id}/say')
def say(conversation_id: int, payload: Optional[SayRequest] = None, user: dict = Depends(require_user)):
    text = (payload.text if payload else '') or ''
    if not isinstance(text, str):
        raise ApiError('text 必须是文本')
    text = text.strip()
    if not text:
        raise ApiError('text 不能为空')
    stream = conversations.prepare_stream(conversation_id, text[:1500])
    stream_context = contextvars.copy_context()
    stream_context.run(set_user, user)
    finished = object()

    def advance():
        try:
            return next(stream)
        except StopIteration:
            return finished

    def close_stream():
        close = getattr(stream, 'close', None)
        if close:
            close()
        set_user(None)

    async def events():
        try:
            while True:
                event = await run_in_threadpool(stream_context.run, advance)
                if event is finished:
                    break
                yield 'data: ' + json.dumps(event, ensure_ascii=False) + '\n\n'
        finally:
            try:
                stream_context.run(close_stream)
            except RuntimeError:
                # The iterator was cancelled while still being entered in its
                # worker context; its own cleanup will run when that call ends.
                pass

    return StreamingResponse(
        events(),
        media_type='text/event-stream; charset=utf-8',
        headers={'Cache-Control': 'no-store', 'Connection': 'close'},
    )
