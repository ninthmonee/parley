"""Speech synthesis payloads."""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class TTSRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    text: Optional[str] = None
    conversation_id: Optional[Any] = None
    gender: Optional[str] = None


class TTSVoicesRequest(BaseModel):
    model_config = ConfigDict(extra='allow')
