"""Grammar lesson and drill payloads."""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class GrammarLesson(BaseModel):
    model_config = ConfigDict(extra='ignore')

    regenerate: bool = False


class GrammarDrill(BaseModel):
    model_config = ConfigDict(extra='ignore')

    topic: Optional[str] = None


class GrammarCheck(BaseModel):
    model_config = ConfigDict(extra='ignore')

    index: Optional[Any] = None
    answer: Optional[str] = None
    skip: bool = False
