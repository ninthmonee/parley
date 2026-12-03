/** SQLite driver for Node (tests, tools) on the built-in node:sqlite module. */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

import { Database } from './database.js';

const tempPath = () => join(mkdtempSync(join(tmpdir(), 'parley-')), 'db.sqlite3');

export function nodeDriver(path = ':memory:') {
  let db = new DatabaseSync(path);
  let cache = new Map();
  const statement = sql => {
    let stmt = cache.get(sql);
    if (!stmt) {
      stmt = db.prepare(sql);
      if (cache.size > 200) cache.clear();
      cache.set(sql, stmt);
    }
    return stmt;
  };
  return {
    async exec(sql) { db.exec(sql); },
    async all(sql, params = []) { return statement(sql).all(...params).map(row => ({ ...row })); },
    async run(sql, params = []) {
      const info = statement(sql).run(...params);
      return { changes: Number(info.changes), lastId: Number(info.lastInsertRowid) };
    },
    async exportBytes() {
      const file = tempPath();
      db.exec(`VACUUM INTO '${file.replaceAll("'", "''")}'`);
      try { return new Uint8Array(readFileSync(file)); } finally { rmSync(file, { force: true }); }
    },
    async importBytes(bytes) {
      const file = tempPath();
      writeFileSync(file, bytes);
      cache = new Map();
      db.close();
      db = new DatabaseSync(file);
    },
    async close() { db.close(); },
    get raw() { return db; },
  };
}

export const openNodeDatabase = path => new Database(nodeDriver(path));

/** A read-only look at a database given as bytes (backup checks). */
export async function openNodeBytes(bytes) {
  const file = tempPath();
  writeFileSync(file, bytes);
  const driver = nodeDriver(file);
  const out = new Database(driver);
  const close = out.close.bind(out);
  out.close = async () => { await close(); rmSync(file, { force: true }); };
  return out;
}
