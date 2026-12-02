"""Conversation, message and lookup payloads."""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra='ignore')

    scenario_id: Optional[Any] = None
    difficulty: Optional[Any] = None


class HintRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    draft: Optional[str] = None


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    difficulty: Optional[Any] = None


class SayRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    text: Optional[str] = None


class SpeechUpload(BaseModel):
    model_config = ConfigDict(extra='ignore')

    audio_base64: Optional[str] = None
    mime: Optional[str] = 'audio/webm'
    duration_ms: Optional[int] = None
    transcript: Optional[str] = None
    pauses: Optional[int] = None


class MessageCheckRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')


class LookupRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    text: Optional[str] = None
    context: Optional[str] = None
