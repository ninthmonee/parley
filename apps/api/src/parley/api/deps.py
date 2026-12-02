"""Shared FastAPI dependencies."""

from typing import AsyncIterator, Optional

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from parley.core.config import SESSION_COOKIE
from parley.core.context import reset_user, set_user
from parley.services import auth


class AuthRequired(Exception):
    """Raised when an endpoint needs a signed-in account."""


def session_token(request: Request) -> Optional[str]:
    return request.cookies.get(SESSION_COOKIE)


async def require_user(request: Request) -> AsyncIterator[dict]:
    """Resolve the signed-in account and scope it to this request.

    FastAPI evaluates this async dependency in the request task before calling
    the endpoint. Sync endpoints then inherit the context variable in their
    worker thread, while the generator cleanup restores the previous value even
    when a streaming response fails or the client disconnects.
    """
    user = await run_in_threadpool(auth.session_user, session_token(request))
    if not user:
        raise AuthRequired()
    marker = set_user(user)
    try:
        yield user
    finally:
        reset_user(marker)
