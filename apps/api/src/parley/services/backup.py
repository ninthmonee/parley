"""Consistent, concurrency-safe SQLite snapshots."""
import os
import sqlite3
import tempfile
from pathlib import Path

from parley.core.context import db_path
from parley.core.errors import ApiError
from parley.db import connection
from parley.db.connection import connect

MAX_BACKUP_BYTES = 100 * 1024 * 1024
REQUIRED_TABLES = {'scenarios', 'conversations', 'messages', 'items', 'reviews'}


def backup_filename():
    return f'parley-{connection.today().isoformat()}.sqlite3'


def create_backup():
    """Return a complete SQLite snapshot of the active user's database."""
    folder = db_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.backup-', suffix='.sqlite3', dir=folder)
    os.close(fd)
    snap = Path(name)
    try:
        dst = sqlite3.connect(snap)
        try:
            with connect() as src:
                src.backup(dst)
        finally:
            dst.close()
        return snap.read_bytes()
    finally:
        snap.unlink(missing_ok=True)


def _replace_database(incoming, target):
    """Swap in a new database file without mixing in the old WAL.

    The old database is checkpointed first so nothing is pending in its
    write-ahead log; the log and shared-memory files are then removed so the
    restored file is not read together with pages that belong to the old one.
    """
    if target.exists():
        db = sqlite3.connect(target, timeout=10)
        try:
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        finally:
            db.close()
    os.replace(incoming, target)
    for suffix in ('-wal', '-shm'):
        Path(str(target) + suffix).unlink(missing_ok=True)


def restore_backup(raw):
    """Validate a SQLite snapshot, keep a safety copy, then replace the active DB."""
    body = bytes(raw or b'')
    if len(body) < 512:
        raise ApiError('备份文件太小，不像是有效的 SQLite 数据库。')
    if len(body) > MAX_BACKUP_BYTES:
        raise ApiError('备份文件超过 100 MB，拒绝恢复。')

    target = db_path()
    folder = target.parent
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.restore-', suffix='.sqlite3', dir=folder)
    os.close(fd)
    incoming = Path(name)
    try:
        incoming.write_bytes(body)
        db = sqlite3.connect(incoming)
        try:
            integrity = db.execute('PRAGMA integrity_check').fetchone()
            if not integrity or str(integrity[0]).lower() != 'ok':
                raise ApiError('备份文件损坏，完整性检查未通过。')
            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            missing = sorted(REQUIRED_TABLES - tables)
            if missing:
                raise ApiError('备份缺少必要的数据表：' + '、'.join(missing))
            counts = {
                table: db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                for table in sorted(REQUIRED_TABLES)
            }
        finally:
            db.close()

        safety_dir = folder / 'backups'
        safety_dir.mkdir(parents=True, exist_ok=True)
        stamp = connection.now().replace(':', '').replace('-', '')
        safety = safety_dir / f'before-restore-{stamp}.sqlite3'
        safety.write_bytes(create_backup())

        _replace_database(incoming, target)
        connection.reset_ready()
        connection.init_db()
        return {
            'restored': True,
            'tables': counts,
            'safety_backup': str(safety),
        }
    finally:
        incoming.unlink(missing_ok=True)
