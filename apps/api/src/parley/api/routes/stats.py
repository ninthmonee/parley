"""History, progress, usage and practice calendar."""

from typing import Optional

from fastapi import APIRouter, Depends, Query

from parley.services import usecases

from ..deps import require_user

router = APIRouter(tags=['stats'])


@router.get('/api/history')
def history(user: dict = Depends(require_user)):
    return usecases.history()


@router.get('/api/stats')
def progress(user: dict = Depends(require_user)):
    return usecases.progress()


@router.get('/api/calendar')
def calendar(month: Optional[str] = Query(None), user: dict = Depends(require_user)):
    return usecases.calendar(month)


@router.get('/api/usage/summary')
def usage_page(days: Optional[str] = Query('30'), user: dict = Depends(require_user)):
    try:
        count = int(days)
    except (TypeError, ValueError):
        count = 30
    count = 0 if count <= 0 else min(count, 365)
    return usecases.usage_summary(count)
