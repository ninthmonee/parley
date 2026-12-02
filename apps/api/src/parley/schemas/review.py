"""Review queue, deterministic checks and notebook item payloads."""

from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict


class ReviewCheck(BaseModel):
    model_config = ConfigDict(extra='ignore')

    id: Optional[int] = None
    mode: Optional[str] = None
    answer: Optional[str] = None


class ReviewRate(BaseModel):
    model_config = ConfigDict(extra='ignore')

    id: Optional[int] = None
    result: Optional[str] = None


class ItemCreate(BaseModel):
    model_config = ConfigDict(extra='ignore')

    entry_type: Optional[str] = None
    kind: Optional[str] = None
    conversation_id: Optional[int] = None
    data: Optional[Dict[str, Any]] = None
    saved: Optional[bool] = None


class ItemPatch(BaseModel):
    model_config = ConfigDict(extra='ignore')

    saved: Optional[bool] = None
    deleted: Optional[bool] = None
