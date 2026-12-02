import assert from 'node:assert/strict';
import { test } from 'node:test';

import { Database } from '../src/db/database.js';
import { LATEST, initDatabase, migrate } from '../src/db/migrations.js';
import { nodeDriver } from '../src/db/node-driver.js';

test('a new database reaches the latest version with the search index', async () => {
  const db = new Database(nodeDriver());
  assert.deepEqual(await initDatabase(db), [1, 2, 3]);
  assert.equal((await db.get('PRAGMA user_version')).user_version, LATEST);
  assert.ok(await db.get("SELECT name FROM sqlite_master WHERE name='items_fts'"));
  assert.deepEqual(await initDatabase(db), []);
});

test('a legacy desktop database is adopted and indexed', async () => {
  const driver = nodeDriver();
  await driver.exec(`CREATE TABLE items (id INTEGER PRIMARY KEY, kind TEXT, conversation_id INTEGER, data TEXT,
    error_type TEXT, saved INTEGER, deleted INTEGER, stage INTEGER, due TEXT, created_at TEXT);
    INSERT INTO items VALUES (7,'mistake',NULL,'{"original":"I am agree"}','grammar',1,0,0,'2026-01-01','x');`);
  await migrate(driver);
  const cols = (await driver.all('PRAGMA table_info(items)')).map(r => r.name);
  for (const c of ['entry_type', 'stability', 'suspended', 'origin']) assert.ok(cols.includes(c), c);
  assert.deepEqual(await driver.all(`SELECT rowid FROM items_fts WHERE items_fts MATCH '"am agr"'`), [{ rowid: 7 }]);
});

test('transactions roll back and other work waits for them', async () => {
  const db = new Database(nodeDriver());
  await db.exec('CREATE TABLE t (x)');
  await assert.rejects(db.tx(async h => {
    await h.run('INSERT INTO t VALUES (?)', [1]);
    throw new Error('boom');
  }));
  assert.equal((await db.get('SELECT COUNT(*) n FROM t')).n, 0);
  const order = [];
  const slow = db.tx(async h => {
    await h.run('INSERT INTO t VALUES (?)', [1]);
    await new Promise(r => setTimeout(r, 20));
    order.push('tx');
  });
  const read = db.get('SELECT COUNT(*) n FROM t').then(r => { order.push('read'); return r.n; });
  await slow;
  assert.equal(await read, 1);
  assert.deepEqual(order, ['tx', 'read']);
  await db.tx(async h => {
    await h.run('INSERT INTO t VALUES (2)');
    await assert.rejects(h.tx(async inner => { await inner.run('INSERT INTO t VALUES (3)'); throw new Error('x'); }));
  });
  assert.deepEqual((await db.all('SELECT x FROM t ORDER BY x')).map(r => r.x), [1, 2]);
  assert.equal((await db.run('INSERT INTO t VALUES (?)', [true])).changes, 1);
});
