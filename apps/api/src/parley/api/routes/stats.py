"""History, progress, usage and practice calendar."""

from typing import Optional

from fastapi import APIRouter, Depends, Query

from parley.core.settings import load_config
from parley.db.connection import connect
from parley.services import catalog, usage

from ..deps import require_user

router = APIRouter(tags=['stats'])


@router.get('/api/history')
def history(user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.history_page(db)


@router.get('/api/stats')
def progress(user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.stats_page(db)


@router.get('/api/calendar')
def calendar(month: Optional[str] = Query(None), user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.calendar_page(db, month)


@router.get('/api/usage/summary')
def usage_page(days: Optional[str] = Query('30'), user: dict = Depends(require_user)):
    try:
        count = int(days)
    except (TypeError, ValueError):
        count = 30
    count = 0 if count <= 0 else min(count, 365)
    with connect() as db:
        return usage.usage_summary(db, count, load_config())
