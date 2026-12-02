"""Grammar topics, lessons, drills and sessions."""

from typing import Optional

from fastapi import APIRouter, Depends

from parley.core.settings import load_config
from parley.db.connection import connect
from parley.schemas.grammar import GrammarCheck, GrammarDrill, GrammarLesson
from parley.services import catalog, grammar

from ..deps import require_user
from ..usage import capture_usage

router = APIRouter(tags=['grammar'])


@router.get('/api/grammar')
def overview(user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.grammar_overview(db)


@router.get('/api/grammar/sessions/{session_id}')
def session(session_id: int, user: dict = Depends(require_user)):
    with connect() as db:
        return grammar.grammar_session(db, session_id)


@router.get('/api/grammar/{topic}')
def topic(topic: str, user: dict = Depends(require_user)):
    with connect() as db:
        return catalog.topic_detail(db, topic)


@router.post('/api/grammar/{topic}/lesson')
def lesson(topic: str, payload: Optional[GrammarLesson] = None, user: dict = Depends(require_user)):
    regenerate = bool(payload and payload.regenerate)
    with capture_usage(f'/api/grammar/{topic}/lesson'):
        return grammar.lesson(load_config(), topic, regenerate=regenerate)


@router.post('/api/grammar/drill')
def drill(payload: Optional[GrammarDrill] = None, user: dict = Depends(require_user)):
    topic = payload.topic if payload else None
    with capture_usage('/api/grammar/drill'):
        return grammar.drill(load_config(), topic)


@router.post('/api/grammar/sessions/{session_id}/check')
def check(session_id: int, payload: Optional[GrammarCheck] = None, user: dict = Depends(require_user)):
    data = payload or GrammarCheck()
    with capture_usage(f'/api/grammar/sessions/{session_id}/check'):
        return grammar.check(load_config(), session_id, data.index, data.answer or '', data.skip)


@router.post('/api/grammar/sessions/{session_id}/finish')
def finish(session_id: int, user: dict = Depends(require_user)):
    return grammar.finish(session_id)
