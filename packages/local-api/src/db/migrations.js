/**
 * Versioned schema migrations (mirror of apps/api/src/parley/db/migrations.py).
 * PRAGMA user_version records the last migration applied; each runs once, in
 * its own transaction. Never edit a shipped migration: append a new one, in
 * both apps.
 */
import { BASELINE_SQL, LEGACY_COLUMNS } from './schema.generated.js';

async function columns(driver, table) {
  return new Set((await driver.all(`PRAGMA table_info(${table})`)).map(row => row.name));
}

async function m001Baseline(driver) {
  await driver.exec(BASELINE_SQL);
  for (const [table, col, decl] of LEGACY_COLUMNS) {
    if (!(await columns(driver, table)).has(col)) {
      await driver.exec(`ALTER TABLE ${table} ADD COLUMN ${col} ${decl}`);
    }
  }
  await driver.exec('CREATE INDEX IF NOT EXISTS items_type_due ON items(entry_type, saved, deleted, due)');
  await driver.exec('CREATE INDEX IF NOT EXISTS usage_events_job ON usage_events(job_id)');
}

export async function fts5TrigramAvailable(driver) {
  try {
    await driver.exec("CREATE VIRTUAL TABLE temp.fts_probe USING fts5(x, tokenize='trigram')");
    await driver.exec('DROP TABLE temp.fts_probe');
    return true;
  } catch {
    return false;
  }
}

/** SQL expression for the searchable text of one item row (JSON string values + error type). */
export function itemSearchText(row) {
  return (
    `COALESCE(CASE WHEN json_valid(${row}.data) `
    + `THEN (SELECT group_concat(value, ' ') FROM json_tree(${row}.data) WHERE type = 'text') `
    + `ELSE ${row}.data END, '') || ' ' || COALESCE(${row}.error_type, '')`
  );
}

async function m002ItemsSearch(driver) {
  if (!(await fts5TrigramAvailable(driver))) return; // catalog falls back to LIKE
  const fresh = itemSearchText('new');
  await driver.exec(`
CREATE VIRTUAL TABLE items_fts USING fts5(body, tokenize='trigram');
INSERT INTO items_fts(rowid, body) SELECT id, ${itemSearchText('items')} FROM items;
CREATE TRIGGER items_fts_insert AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, body) VALUES (new.id, ${fresh});
END;
CREATE TRIGGER items_fts_update AFTER UPDATE OF data, error_type ON items BEGIN
  DELETE FROM items_fts WHERE rowid = old.id;
  INSERT INTO items_fts(rowid, body) VALUES (new.id, ${fresh});
END;
CREATE TRIGGER items_fts_delete AFTER DELETE ON items BEGIN
  DELETE FROM items_fts WHERE rowid = old.id;
END;
`);
}

async function m003UsageRequestId(driver) {
  if (!(await columns(driver, 'usage_events')).has('request_id')) {
    await driver.exec('ALTER TABLE usage_events ADD COLUMN request_id TEXT');
  }
  await driver.exec('CREATE INDEX IF NOT EXISTS usage_events_request ON usage_events(request_id)');
}

export const MIGRATIONS = [
  [1, 'baseline', m001Baseline],
  [2, 'items_search', m002ItemsSearch],
  [3, 'usage_request_id', m003UsageRequestId],
];
export const LATEST = MIGRATIONS[MIGRATIONS.length - 1][0];

export async function currentVersion(driver) {
  return (await driver.all('PRAGMA user_version'))[0].user_version;
}

/** Bring the database up to LATEST; returns the versions applied. */
export async function migrate(driver) {
  const applied = [];
  for (const [version, , step] of MIGRATIONS) {
    if (version <= await currentVersion(driver)) continue;
    await driver.exec('BEGIN IMMEDIATE');
    try {
      await step(driver);
      await driver.exec(`PRAGMA user_version = ${version}`);
      await driver.exec('COMMIT');
      applied.push(version);
    } catch (err) {
      await driver.exec('ROLLBACK');
      throw err;
    }
  }
  return applied;
}

/** Open-time setup: WAL where the platform allows it, foreign keys, migrations. */
export async function initDatabase(db) {
  return db.exclusive(async driver => {
    try { await driver.exec('PRAGMA journal_mode = WAL'); } catch { /* not every platform */ }
    await driver.exec('PRAGMA foreign_keys = ON');
    return migrate(driver);
  });
}
