/**
 * SQLite for the local back end: the official WebAssembly build, stored in the
 * origin-private file system through the "opfs-sahpool" VFS (no special HTTP
 * headers needed, works in Android WebView). Runs in its own worker so queries
 * never block the UI.
 *
 * Messages: { id, op, h, sql, params, bytes } -> { id, ok, value | error }.
 * h is a database handle: 'main' or a probe opened from backup bytes.
 */
import sqlite3InitModule from '@sqlite.org/sqlite-wasm';

const FILE = '/parley.sqlite3';
let sqlite3 = null;
let pool = null;
const dbs = new Map();
let probes = 0;

function openMain() {
  const db = pool ? new pool.OpfsSAHPoolDb(FILE) : new sqlite3.oo1.DB(':memory:');
  dbs.set('main', db);
  return db;
}

/** Load bytes into a fresh in-memory database (sqlite3_deserialize). */
function memoryFromBytes(bytes) {
  const db = new sqlite3.oo1.DB(':memory:');
  const { capi, wasm } = sqlite3;
  const p = wasm.allocFromTypedArray(bytes);
  const rc = capi.sqlite3_deserialize(db.pointer, 'main', p, bytes.length, bytes.length,
    capi.SQLITE_DESERIALIZE_FREEONCLOSE | capi.SQLITE_DESERIALIZE_RESIZEABLE);
  if (rc) {
    db.close();
    throw new Error('not a database (' + rc + ')');
  }
  return db;
}

const db = h => {
  const found = dbs.get(h || 'main');
  if (!found) throw new Error('database closed');
  return found;
};
const bindOf = params => (params && params.length ? params : undefined);

const ops = {
  async init() {
    sqlite3 = await sqlite3InitModule({ print: () => {}, printErr: () => {} });
    try {
      pool = await sqlite3.installOpfsSAHPoolVfs({ name: 'parley', directory: '/.parley-db', initialCapacity: 6 });
    } catch (err) {
      pool = null; // no OPFS: everything works, but only until the app is closed
      console.warn('[parley] OPFS unavailable, using a temporary database', err);
    }
    openMain();
    return { persistent: Boolean(pool), sqlite: sqlite3.version.libVersion };
  },
  exec({ h, sql }) { db(h).exec(sql); return null; },
  all({ h, sql, params }) {
    return db(h).exec({ sql, bind: bindOf(params), rowMode: 'object', returnValue: 'resultRows' });
  },
  run({ h, sql, params }) {
    const d = db(h);
    d.exec({ sql, bind: bindOf(params) });
    return { changes: d.changes(), lastId: Number(sqlite3.capi.sqlite3_last_insert_rowid(d.pointer)) };
  },
  exportBytes({ h }) { return sqlite3.capi.sqlite3_js_db_export(db(h).pointer); },
  importBytes({ bytes }) {
    const probe = memoryFromBytes(bytes); // refuse garbage before touching the real file
    probe.close();
    db('main').close();
    dbs.delete('main');
    if (pool) {
      pool.importDb(FILE, bytes);
      openMain();
    } else {
      dbs.set('main', memoryFromBytes(bytes));
    }
    return null;
  },
  openBytes({ bytes }) {
    const h = 'probe' + (probes += 1);
    dbs.set(h, memoryFromBytes(bytes));
    return h;
  },
  close({ h }) {
    const d = dbs.get(h);
    if (d && h !== 'main') { d.close(); dbs.delete(h); }
    return null;
  },
};

self.onmessage = async ({ data }) => {
  try {
    const value = await ops[data.op](data);
    const transfer = value instanceof Uint8Array ? [value.buffer] : [];
    self.postMessage({ id: data.id, ok: true, value }, transfer);
  } catch (err) {
    self.postMessage({ id: data.id, ok: false, error: String(err?.message || err) });
  }
};
