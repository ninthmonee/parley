/**
 * Parley's back end as an in-process library: the phone app (and tests) call
 * startLocalApi() once with a database driver, a key/value store, a file store
 * and an http client, then pass every /api request to handle().
 */
import { configureRuntime, fetchHttp, memoryFiles, memoryStorage, rt } from './core/runtime.js';
import { Database } from './db/database.js';
import { initDatabase } from './db/migrations.js';
import { handle } from './api/router.js';
import { recoverGenerationJobs } from './services/scenarios.js';
import { purgeExpired } from './services/speech.js';
import { installUsage } from './services/usage.js';

export { handle };
export { Database };
export * as time from './core/time.js';

/**
 * parts: { driver, storage, files, http, openBytes, log }
 *   driver     SQLite driver (exec/all/run, exportBytes, importBytes)
 *   openBytes  (bytes) -> Promise<Database-like> for checking a backup before restoring it
 */
export async function startLocalApi(parts) {
  const db = parts.db || new Database(parts.driver);
  configureRuntime({
    db,
    storage: parts.storage || memoryStorage(),
    files: parts.files || memoryFiles(),
    http: parts.http || fetchHttp(),
    log: parts.log || console,
  });
  rt.openBytes = parts.openBytes || (async () => { throw new Error('openBytes not available'); });
  await initDatabase(db);
  installUsage();
  await recoverGenerationJobs();
  purgeExpired().catch(() => {});
  return { handle, db };
}
