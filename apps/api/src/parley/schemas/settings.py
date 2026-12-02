"""Settings and theme payloads.

Unknown keys are deliberately accepted: the settings screen can ship a new
option before the API knows about it, and the service layer owns validation.
"""

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra='allow')

    provider: Optional[Any] = None
    base_url: Optional[Any] = None
    api_key: Optional[Any] = None
    clear_api_key: Optional[Any] = None
    model: Optional[Any] = None
    analysis_model: Optional[Any] = None
    extra: Optional[Any] = None
    json_mode: Optional[Any] = None
    profile: Optional[Any] = None
    level: Optional[Any] = None
    daily_work: Optional[Any] = None
    daily_life: Optional[Any] = None
    live_check: Optional[Any] = None
    tts_auto: Optional[Any] = None
    voice: Optional[Any] = None
    rate: Optional[Any] = None
    listening_mode: Optional[Any] = None
    listen_first: Optional[Any] = None
    onboarded: Optional[Any] = None
    onboarding_step: Optional[Any] = None
    brief_open: Optional[Any] = None
    theme: Optional[Any] = None
    theme_custom: Optional[Any] = None
    price_input: Optional[Any] = None
    price_output: Optional[Any] = None
    tts_provider: Optional[Any] = None
    tts_base_url: Optional[Any] = None
    tts_api_key: Optional[Any] = None
    clear_tts_api_key: Optional[Any] = None
    tts_model: Optional[Any] = None
    tts_female: Optional[Any] = None
    tts_male: Optional[Any] = None
    tts_coach: Optional[Any] = None
    tts_tags: Optional[Any] = None
    tts_default: Optional[Any] = None


class ThemeRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    prompt: Optional[str] = None
