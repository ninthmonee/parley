/**
 * Whole-database snapshots (mirror of services/backup.py). The file format is a
 * plain SQLite database, the same as the desktop app's backup, so either app
 * can restore the other's.
 */
import { ApiError } from '../core/errors.js';
import { rt } from '../core/runtime.js';
import { now, today } from '../core/time.js';
import { initDatabase } from '../db/migrations.js';

export const MAX_BACKUP_BYTES = 100 * 1024 * 1024;
export const REQUIRED_TABLES = ['scenarios', 'conversations', 'messages', 'items', 'reviews'];

export const backupFilename = () => `parley-${today()}.sqlite3`;

/** Bytes of a consistent snapshot of the database. */
export async function createBackup() {
  return rt.db.exclusive(driver => driver.exportBytes());
}

export async function restoreBackup(raw) {
  const body = raw instanceof Uint8Array ? raw : new Uint8Array(raw || []);
  if (body.length < 512) throw new ApiError('备份文件太小，不像是有效的 SQLite 数据库。');
  if (body.length > MAX_BACKUP_BYTES) throw new ApiError('备份文件超过 100 MB，拒绝恢复。');
  const header = new TextDecoder().decode(body.subarray(0, 15));
  if (header !== 'SQLite format 3') throw new ApiError('备份文件损坏，完整性检查未通过。');
  let counts;
  const probe = await rt.openBytes(body).catch(() => null);
  if (!probe) throw new ApiError('备份文件损坏，完整性检查未通过。');
  try {
    const integrity = await probe.all('PRAGMA integrity_check').catch(() => []);
    if (!integrity.length || String(Object.values(integrity[0])[0]).toLowerCase() !== 'ok') {
      throw new ApiError('备份文件损坏，完整性检查未通过。');
    }
    const tables = new Set((await probe.all("SELECT name FROM sqlite_master WHERE type='table'")).map(r => r.name));
    const missing = REQUIRED_TABLES.filter(t => !tables.has(t)).sort();
    if (missing.length) throw new ApiError('备份缺少必要的数据表：' + missing.join('、'));
    counts = {};
    for (const table of [...REQUIRED_TABLES].sort()) counts[table] = Object.values((await probe.all(`SELECT COUNT(*) FROM ${table}`))[0])[0];
  } finally {
    await probe.close?.();
  }
  const stamp = now().replaceAll(':', '').replaceAll('-', '');
  const safety = `backups/before-restore-${stamp}.sqlite3`;
  await rt.files.write(safety, await createBackup());
  await rt.db.exclusive(driver => driver.importBytes(body));
  await initDatabase(rt.db);
  return { restored: true, tables: counts, safety_backup: safety };
}
