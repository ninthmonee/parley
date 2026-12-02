"""Local-only access guard."""

import json
from urllib.parse import urlparse

ALLOWED_HOSTS = {'127.0.0.1', 'localhost'}
MAX_BODY = 200_000
# Uploads that legitimately exceed MAX_BODY; each route enforces its own cap.
LARGE_BODY_PATHS = {'/api/backup/restore'}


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
            if scope['method'] in ('POST', 'PUT', 'PATCH') and scope.get('path') not in LARGE_BODY_PATHS:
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
