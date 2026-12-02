"""Speech synthesis endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, Response

from parley.core.errors import ApiError
from parley.providers import tts
from parley.schemas.tts import TTSRequest, TTSVoicesRequest
from parley.services.tts_service import list_voices, synthesize

from ..deps import require_user

router = APIRouter(tags=['tts'])


@router.post('/api/tts/voices')
def voices(payload: Optional[TTSVoicesRequest] = None, user: dict = Depends(require_user)):
    try:
        return list_voices()
    except tts.TTSError as err:
        raise ApiError(str(err), 502)


def _speak(payload: Optional[TTSRequest], preview: bool = False):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    try:
        audio, mime, conversation_id = synthesize(data, preview=preview)
    except tts.TTSError as err:
        raise ApiError(str(err), 502)
    return Response(audio, media_type=mime,
                    headers={'Cache-Control': 'private, max-age=86400'})


@router.post('/api/tts')
def speak(payload: Optional[TTSRequest] = None, user: dict = Depends(require_user)):
    return _speak(payload)


@router.post('/api/tts/preview')
def preview(payload: Optional[TTSRequest] = None, user: dict = Depends(require_user)):
    return _speak(payload, preview=True)
