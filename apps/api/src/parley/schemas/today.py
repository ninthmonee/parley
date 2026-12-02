"""Scenario, challenge and series payloads."""

from typing import Optional

from pydantic import BaseModel, ConfigDict


class TodayGenerate(BaseModel):
    model_config = ConfigDict(extra='ignore')

    replace: bool = False


class CustomScenario(BaseModel):
    model_config = ConfigDict(extra='ignore')

    description: Optional[str] = None


class SeriesCreate(BaseModel):
    model_config = ConfigDict(extra='ignore')

    premise_key: Optional[str] = None
    premise: Optional[str] = None


class ChallengeStart(BaseModel):
    model_config = ConfigDict(extra='ignore')
