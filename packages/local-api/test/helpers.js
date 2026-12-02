/** A fresh in-memory runtime for each test. */
import { configureRuntime, memoryFiles, memoryStorage } from '../src/core/runtime.js';
import { setClock } from '../src/core/time.js';
import { Database } from '../src/db/database.js';
import { initDatabase } from '../src/db/migrations.js';
import { nodeDriver } from '../src/db/node-driver.js';

export async function freshRuntime({ config = null, clock = '2026-12-02T10:00:00', http = null } = {}) {
  const db = new Database(nodeDriver(':memory:'));
  await initDatabase(db);
  const storage = memoryStorage(config ? { config } : {});
  configureRuntime({ db, storage, files: memoryFiles(), ...(http ? { http } : {}), log: { warn() {}, info() {} } });
  setClock(() => new Date(clock));
  return db;
}
