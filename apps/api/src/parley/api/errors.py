"""JSON error shapes kept compatible with the original HTTP server."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from parley.core.errors import ApiError, UpstreamError

from .deps import AuthRequired


def _api_error(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=getattr(exc, 'status', 400), content={'error': str(exc)})


def _auth_required(request: Request, exc: AuthRequired) -> JSONResponse:
    return JSONResponse(status_code=401, content={'error': '请先登录', 'auth': True})


def _upstream_error(request: Request, exc: UpstreamError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={'error': str(exc), 'code': exc.code})


def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = '.'.join(str(part) for part in first.get('loc', ()) if part not in ('body', 'query', 'path'))
    message = str(first.get('msg') or '请求格式错误')
    bad_json = any(item.get('type') == 'json_invalid' for item in errors)
    detail = [{'loc': [str(part) for part in item.get('loc', ())],
               'msg': str(item.get('msg') or ''), 'type': str(item.get('type') or '')}
              for item in errors]
    return JSONResponse(status_code=400 if bad_json else 422,
                        content={'error': '请求不是有效的 JSON' if bad_json
                                 else (f'{loc}: {message}' if loc else message),
                                 'detail': detail})


def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 404:
        message = 'not found'
    else:
        message = str(exc.detail or '')
    return JSONResponse(status_code=exc.status_code, content={'error': message})


def install_error_handlers(app) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(AuthRequired, _auth_required)
    app.add_exception_handler(UpstreamError, _upstream_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
