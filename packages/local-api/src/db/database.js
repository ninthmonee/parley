/**
 * One SQLite connection shared by the whole app, with the transaction rules the
 * Python services got from per-request connections:
 *
 * - Every statement outside a transaction runs on its own (autocommit) and
 *   waits for any open transaction to finish first.
 * - db.tx(fn) runs fn(handle) inside BEGIN IMMEDIATE ... COMMIT; statements
 *   through `handle` are part of it, everything else waits. A failure rolls
 *   back. Nested handle.tx(fn) uses a SAVEPOINT.
 * - Keep network calls out of tx(): other work waits until it ends.
 *
 * Drivers implement: exec(sql) for scripts, all(sql, params) -> rows,
 * run(sql, params) -> { changes, lastId }, and optionally close().
 */

function normalise(params = []) {
  return params.map(value => {
    if (value === undefined) return null;
    if (typeof value === 'boolean') return value ? 1 : 0;
    return value;
  });
}

export class Mutex {
  #tail = Promise.resolve();
  lock() {
    let release;
    const next = new Promise(resolve => { release = resolve; });
    const ready = this.#tail.then(() => release);
    this.#tail = this.#tail.then(() => next);
    return ready;
  }
}

class Handle {
  constructor(driver, depth) {
    this.driver = driver;
    this.depth = depth;
  }
  all(sql, params) { return this.driver.all(sql, normalise(params)); }
  async get(sql, params) { return (await this.driver.all(sql, normalise(params)))[0] ?? null; }
  run(sql, params) { return this.driver.run(sql, normalise(params)); }
  exec(sql) { return this.driver.exec(sql); }
  /** First column of the first row (fetchone()[0]), or null. */
  async value(sql, params) { const row = await this.get(sql, params); return row ? Object.values(row)[0] : null; }
  async tx(fn) {
    const name = `sp${this.depth}`;
    await this.driver.exec(`SAVEPOINT ${name}`);
    try {
      const result = await fn(new Handle(this.driver, this.depth + 1));
      await this.driver.exec(`RELEASE ${name}`);
      return result;
    } catch (err) {
      await this.driver.exec(`ROLLBACK TO ${name}`);
      await this.driver.exec(`RELEASE ${name}`);
      throw err;
    }
  }
}

export class Database {
  #mutex = new Mutex();

  constructor(driver) {
    this.driver = driver;
  }

  async #locked(fn) {
    const release = await this.#mutex.lock();
    try { return await fn(); } finally { release(); }
  }

  all(sql, params) { return this.#locked(() => this.driver.all(sql, normalise(params))); }
  async get(sql, params) { return (await this.all(sql, params))[0] ?? null; }
  run(sql, params) { return this.#locked(() => this.driver.run(sql, normalise(params))); }
  exec(sql) { return this.#locked(() => this.driver.exec(sql)); }
  /** First column of the first row (fetchone()[0]), or null. */
  async value(sql, params) { const row = await this.get(sql, params); return row ? Object.values(row)[0] : null; }

  tx(fn) {
    return this.#locked(async () => {
      await this.driver.exec('BEGIN IMMEDIATE');
      try {
        const result = await fn(new Handle(this.driver, 1));
        await this.driver.exec('COMMIT');
        return result;
      } catch (err) {
        try { await this.driver.exec('ROLLBACK'); } catch { /* already rolled back */ }
        throw err;
      }
    });
  }

  /** Run fn(driver) with nothing else touching the connection (backup, restore, migrations). */
  exclusive(fn) { return this.#locked(() => fn(this.driver)); }

  close() { return this.#locked(() => this.driver.close?.()); }
}
