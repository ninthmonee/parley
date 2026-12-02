"""Built front-end assets, development reload events and SPA fallback."""

import json
import os
import time
from pathlib import Path
from typing import Optional, Tuple

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from parley.core.errors import ApiError
from parley.web.static import (DEV_SCRIPT, TYPES, asset_versions,
                               resolve_static, static_asset)

router = APIRouter(tags=['static'])

GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


def _dev() -> bool:
    return os.environ.get('PARLEY_DEV') == '1'


def _resolve(path: str) -> Optional[Tuple[str, bool]]:
    return resolve_static(path)


def _asset_response(request: Request, name: str, immutable: bool) -> Response:
    try:
        body, packed, etag = static_asset(name)
    except OSError:
        raise ApiError('not found', 404)
    if _dev() and name == 'index.html':
        body = body.replace(b'</head>', DEV_SCRIPT.encode('utf-8') + b'\n</head>', 1)
        packed, etag = None, '"dev-' + etag.strip('"') + '"'
    cache = 'public, max-age=31536000, immutable' if immutable else 'no-cache'
    if etag in [tag.strip() for tag in (request.headers.get('if-none-match') or '').split(',')]:
        return Response(status_code=304, headers={'ETag': etag, 'Cache-Control': cache})
    use_gzip = packed is not None and 'gzip' in (request.headers.get('accept-encoding') or '').lower()
    out = packed if use_gzip else body
    headers = {'ETag': etag, 'Cache-Control': cache}
    if packed is not None:
        headers['Vary'] = 'Accept-Encoding'
    if use_gzip:
        headers['Content-Encoding'] = 'gzip'
    content = b'' if request.method == 'HEAD' else out
    return Response(content, media_type=TYPES.get(Path(name).suffix, 'application/octet-stream'),
                    headers=headers)


@router.get('/__dev/events', include_in_schema=False)
def dev_events():
    if not _dev():
        raise ApiError('not found', 404)

    def events():
        sent = last = None
        quiet = 0.0
        try:
            while True:
                now = asset_versions()
                if now == last and now != sent:
                    yield 'data: ' + json.dumps({'assets': now}) + '\n\n'
                    sent, quiet = now, 0.0
                elif quiet > 15:
                    yield ': ping\n\n'
                    quiet = 0.0
                last = now
                time.sleep(0.3)
                quiet += 0.3
        except GONE:
            return

    return StreamingResponse(events(), media_type='text/event-stream; charset=utf-8',
                             headers={'Cache-Control': 'no-store'})


@router.api_route('/', methods=['GET', 'HEAD'], include_in_schema=False)
def index(request: Request):
    return _asset_response(request, 'index.html', immutable=False)


@router.api_route('/{path:path}', methods=['GET', 'HEAD'], include_in_schema=False)
def static_or_spa(path: str, request: Request):
    url_path = '/' + path
    if path == 'api' or path.startswith('api/'):
        return JSONResponse({'error': 'not found'}, status_code=404)
    if path == '__dev' or path.startswith('__dev/'):
        return JSONResponse({'error': 'not found'}, status_code=404)

    hit = _resolve(url_path)
    if hit:
        return _asset_response(request, hit[0], hit[1])
    if not Path(path).suffix and not path.startswith(('assets/', 'fonts/')):
        return _asset_response(request, 'index.html', immutable=False)
    return JSONResponse({'error': 'not found'}, status_code=404)
