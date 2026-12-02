"""Sign-in and registration payloads."""

from typing import Optional

from pydantic import BaseModel, ConfigDict


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    username: Optional[str] = None
    password: Optional[str] = None
    display_name: Optional[str] = None


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra='ignore')

    username: Optional[str] = None
    password: Optional[str] = None
