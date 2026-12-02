/** SQLite driver for Node (tests, tools) on the built-in node:sqlite module. */
import { DatabaseSync } from 'node:sqlite';

import { Database } from './database.js';

export function nodeDriver(path = ':memory:') {
  const db = new DatabaseSync(path);
  const cache = new Map();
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
    async close() { db.close(); },
    raw: db,
  };
}

export const openNodeDatabase = path => new Database(nodeDriver(path));
