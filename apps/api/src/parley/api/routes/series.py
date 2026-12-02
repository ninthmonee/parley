"""Story series and challenge endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.settings import load_config
from parley.schemas.today import SeriesCreate
from parley.services import series, usecases

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['series'])


@router.get('/api/series')
def series_list(user: dict = Depends(require_user)):
    return usecases.series_index()


@router.get('/api/series/{series_id}')
def series_detail(series_id: int, user: dict = Depends(require_user)):
    return usecases.series_detail(series_id)


@router.post('/api/series')
def create_series(payload: Optional[SeriesCreate] = None, user: dict = Depends(require_user)):
    data = payload or SeriesCreate()
    with capture_usage('/api/series'):
        return series.create(load_config(), data.premise_key, data.premise)


@router.post('/api/series/{series_id}/next')
def next_episode(series_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/series/{series_id}/next'):
        return series.next_episode(load_config(), series_id)


@router.get('/api/challenges')
def challenges(user: dict = Depends(require_user)):
    return usecases.challenges()


@router.post('/api/challenges/{key}/start')
def start_challenge(key: str, user: dict = Depends(require_user)):
    with capture_usage(f'/api/challenges/{key}/start'):
        return series.start_challenge(load_config(), key)
