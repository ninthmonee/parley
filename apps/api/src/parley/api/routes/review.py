"""Review queue, notebook items and learning statistics."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.errors import ApiError
from parley.schemas.review import ItemCreate, ItemPatch, ReviewCheck, ReviewRate
from parley.services import review, usecases

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['review'])


@router.get('/api/review')
def review_queue(type: Optional[str] = None, user: dict = Depends(require_user)):
    return usecases.review_queue(type or 'all')


@router.get('/api/review/calibration')
def review_calibration(user: dict = Depends(require_user)):
    return usecases.review_calibration()


@router.get('/api/items')
def items(limit: int = 50, offset: int = 0, q: Optional[str] = None,
          kind: Optional[str] = None, entry_type: Optional[str] = None,
          user: dict = Depends(require_user)):
    return usecases.notebook_items(
        limit=limit, offset=offset, q=q or '',
        kind=kind or '', entry_type=entry_type or '',
    )


@router.post('/api/items')
def create_item(payload: Optional[ItemCreate] = None, user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    return usecases.create_item(data)


@router.post('/api/review/check')
def check(payload: Optional[ReviewCheck] = None, user: dict = Depends(require_user)):
    data = payload.model_dump() if payload else {}
    return review.check(data)


@router.post('/api/review/rate')
def rate(payload: Optional[ReviewRate] = None, user: dict = Depends(require_user)):
    data = payload or ReviewRate()
    if data.result not in review.RATINGS:
        raise ApiError('result 必须是 again / hard / good / easy')
    return usecases.rate_item(data.id, data.result)


@router.post('/api/items/dedupe')
def dedupe_items(user: dict = Depends(require_user)):
    return usecases.dedupe_items()


@router.post('/api/items/{item_id}/enrich')
def enrich_item(item_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/items/{item_id}/enrich'):
        return usecases.enrich_item(item_id)


@router.post('/api/items/{item_id}/dispute')
def dispute_item(item_id: int, payload: Optional[dict] = None, user: dict = Depends(require_user)):
    reason = (payload or {}).get('reason') if isinstance(payload, dict) else ''
    return usecases.dispute_item(item_id, reason if isinstance(reason, str) else '')


@router.post('/api/items/{item_id}')
def update_item(item_id: int, payload: Optional[ItemPatch] = None, user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    return usecases.update_item(item_id, data)
