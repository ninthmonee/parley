"""Health, backup and transport-level endpoints."""

from fastapi import APIRouter, Depends, Request, Response

from parley import __version__
from parley.core.errors import ApiError
from parley.db.connection import today
from parley.services.backup import MAX_BACKUP_BYTES, create_backup, restore_backup

from ..deps import require_user

router = APIRouter(tags=['system'])


@router.get('/api/health')
def health():
    return {'ok': True, 'version': __version__}


@router.get('/api/backup')
def backup(user: dict = Depends(require_user)):
    body = create_backup()
    name = f'parley-{today().isoformat()}.sqlite3'
    return Response(body, media_type='application/x-sqlite3',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.post('/api/backup/restore')
async def restore(request: Request, user: dict = Depends(require_user)):
    too_big = ApiError('备份文件超过 100 MB，拒绝恢复。')
    try:
        declared = int(request.headers.get('content-length') or 0)
    except ValueError:
        declared = 0
    if declared > MAX_BACKUP_BYTES:
        raise too_big
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BACKUP_BYTES:
            raise too_big
        chunks.append(chunk)
    return restore_backup(b''.join(chunks))
