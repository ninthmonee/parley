"""Review queue, notebook items and learning statistics."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.errors import ApiError
from parley.core.settings import load_config
from parley.db.connection import connect
from parley.schemas.review import ItemCreate, ItemPatch, ReviewCheck, ReviewRate
from parley.services import catalog, review

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['review'])


@router.get('/api/review')
def review_queue(type: Optional[str] = None, user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.review_page(db, type or 'all', load_config())


@router.get('/api/review/calibration')
def review_calibration(user: dict = Depends(require_user)):
    cfg = load_config()
    with connect() as db:
        return review.calibration(db, review.target_retention(cfg))


@router.get('/api/items')
def items(limit: int = 50, offset: int = 0, q: Optional[str] = None,
          kind: Optional[str] = None, entry_type: Optional[str] = None,
          user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.items_page(
            db, limit=limit, offset=offset, q=q or '',
            kind=kind or '', entry_type=entry_type or '',
        )


@router.post('/api/items')
def create_item(payload: Optional[ItemCreate] = None, user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    with connect() as db:
        return review.create_item(db, data)


@router.post('/api/review/check')
def check(payload: Optional[ReviewCheck] = None, user: dict = Depends(require_user)):
    data = payload.model_dump() if payload else {}
    return review.check(data)


@router.post('/api/review/rate')
def rate(payload: Optional[ReviewRate] = None, user: dict = Depends(require_user)):
    data = payload or ReviewRate()
    if data.result not in review.RATINGS:
        raise ApiError('result 必须是 again / hard / good / easy')
    with connect() as db:
        cfg = load_config()
        return review.rate_item(
            db, data.id, data.result, review.target_retention(cfg),
        )


@router.post('/api/items/dedupe')
def dedupe_items(user: dict = Depends(require_user)):
    with connect() as db:
        return review.dedupe_items(db)


@router.post('/api/items/{item_id}/enrich')
def enrich_item(item_id: int, user: dict = Depends(require_user)):
    with capture_usage(f'/api/items/{item_id}/enrich'):
        with connect() as db:
            return review.enrich_item(db, item_id, load_config())


@router.post('/api/items/{item_id}')
def update_item(item_id: int, payload: Optional[ItemPatch] = None, user: dict = Depends(require_user)):
    data = payload.model_dump(exclude_unset=True) if payload else {}
    with connect() as db:
        return review.update_item(db, item_id, data)
