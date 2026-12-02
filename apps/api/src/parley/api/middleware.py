"""Local-only access guard and per-request context (ID, timing, failures)."""

import json
import re
import time
from urllib.parse import urlparse

from parley.core.observability import bind_request_id, fields, log, new_request_id, reset_request_id

ALLOWED_HOSTS = {'127.0.0.1', 'localhost'}
MAX_BODY = 200_000
# Uploads that legitimately exceed MAX_BODY (backups, recorded audio as base64);
# each route enforces its own cap.
LARGE_BODY_PATHS = re.compile(r'^/api/(backup/restore|messages/\d+/speech|asr)$')


def _allowed_host(value: str) -> bool:
    if not value:
        return False
    if value.startswith('['):
        host = value[1:value.find(']')] if ']' in value else value
    else:
        host = value.rsplit(':', 1)[0] if ':' in value else value
    return host.lower() in ALLOWED_HOSTS


def _allowed_origin(value: str) -> bool:
    if not value:
        return True
    try:
        return (urlparse(value).hostname or '').lower() in ALLOWED_HOSTS
    except ValueError:
        return False


class LocalOnlyMiddleware:
    """Reject requests whose Host (or browser Origin) is not this computer."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            headers = {key.decode('latin-1').lower(): value.decode('latin-1')
                       for key, value in scope.get('headers') or []}
            if not _allowed_host(headers.get('host', '')) or not _allowed_origin(headers.get('origin', '')):
                await _reject(send, 403, {'error': 'forbidden'})
                return
            if scope['method'] in ('POST', 'PUT', 'PATCH') and not LARGE_BODY_PATHS.match(scope.get('path') or ''):
                try:
                    length = int(headers.get('content-length') or 0)
                except ValueError:
                    length = 0
                if length > MAX_BODY:
                    await _reject(send, 400, {'error': '请求太大'})
                    return
        await self.app(scope, receive, send)


async def _reject(send, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    await send({
        'type': 'http.response.start',
        'status': status,
        'headers': [(b'content-type', b'application/json; charset=utf-8'),
                    (b'content-length', str(len(body)).encode('ascii')),
                    (b'cache-control', b'no-store')],
    })
    await send({'type': 'http.response.body', 'body': body})


class RequestContextMiddleware:
    """Give each request an ID, log one line per API call, and catch crashes.

    Outermost middleware: the ID is bound before anything else runs, returned
    as ``X-Request-ID``, and an unexpected exception becomes a JSON 500 that
    carries the ID instead of a bare stack trace.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = {key.decode('latin-1').lower(): value.decode('latin-1')
                   for key, value in scope.get('headers') or []}
        rid = new_request_id(headers.get('x-request-id'))
        token = bind_request_id(rid)
        started = time.perf_counter()
        state = {'status': 500, 'started': False}

        async def send_with_id(message):
            if message['type'] == 'http.response.start':
                state['status'] = message['status']
                state['started'] = True
                message = {**message, 'headers': [*message.get('headers', []),
                                                  (b'x-request-id', rid.encode('ascii'))]}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception('unhandled error ' + fields(id=rid, method=scope['method'], path=scope['path']))
            if not state['started']:
                await _reject(send_with_id, 500, {
                    'error': f'服务器出错了，请稍后再试（编号 {rid}）。', 'request_id': rid,
                })
        finally:
            path = scope.get('path', '')
            if path.startswith('/api/'):
                log.info('request ' + fields(
                    id=rid, method=scope['method'], path=path, status=state['status'],
                    ms=round((time.perf_counter() - started) * 1000, 1),
                ))
            reset_request_id(token)
