"""Settings, connection test and theme generation."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.settings import load_config, public_config, test_connection, update_config
from parley.schemas.settings import SettingsPatch, ThemeRequest
from parley.services import themes

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['settings'])


@router.get('/api/settings')
def get_settings(user: dict = Depends(require_user)):
    return public_config(load_config())


@router.post('/api/settings')
def save_settings(payload: Optional[SettingsPatch] = None, user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    return update_config(data)


@router.post('/api/settings/test')
def test_settings(user: dict = Depends(require_user)):
    cfg = load_config()
    with capture_usage('/api/settings/test'):
        return test_connection(cfg)


@router.post('/api/theme/generate')
def generate_theme(payload: Optional[ThemeRequest] = None, user: dict = Depends(require_user)):
    prompt = (payload.prompt if payload else '') or ''
    cfg = load_config()
    with capture_usage('/api/theme/generate'):
        return themes.generate(cfg, prompt)
