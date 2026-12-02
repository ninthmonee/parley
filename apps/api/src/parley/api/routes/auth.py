"""Account endpoints."""

from typing import Optional

from fastapi import APIRouter, Request, Response

from parley.core.security import session_cookie_header
from parley.schemas.auth import LoginRequest, RegisterRequest
from parley.services import auth

from ..deps import session_token

router = APIRouter(tags=['auth'])


def _sign_in(response: Response, token: str) -> None:
    response.headers.append('set-cookie', session_cookie_header(token))


def _sign_out(response: Response) -> None:
    response.headers.append('set-cookie', session_cookie_header(clear=True))


@router.get('/api/auth/me')
def me(request: Request):
    return {'user': auth.session_user(session_token(request)), 'has_users': auth.has_users()}


@router.post('/api/auth/register')
def register(response: Response, payload: Optional[RegisterRequest] = None):
    data = payload or RegisterRequest()
    user = auth.create_user(data.username, data.password, data.display_name or '')
    _sign_in(response, auth.new_session(user))
    return {'user': user}


@router.post('/api/auth/login')
def login(response: Response, payload: Optional[LoginRequest] = None):
    data = payload or LoginRequest()
    user = auth.check_login(data.username, data.password)
    _sign_in(response, auth.new_session(user))
    return {'user': user}


@router.post('/api/auth/logout')
def logout(request: Request, response: Response):
    token = session_token(request)
    if token:
        auth.end_session(token)
    _sign_out(response)
    return {'ok': True}
