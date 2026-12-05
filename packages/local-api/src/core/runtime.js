/**
 * Process-wide services the Python code reached through globals (sqlite3,
 * files under data/, urllib, the clock). The host — the mobile app, or the
 * tests — installs them once with configureRuntime().
 *
 *   db       Database (db/database.js)
 *   storage  async key/value store for settings: get(key) -> value|null, set(key, value)
 *   files    async file store: write(path, Uint8Array), read(path), remove(path),
 *            list(dir) -> [{name, size, mtime}], url(path) -> string usable as <audio src>
 *   http     { fetch, request } — fetch for streaming, request for plain calls
 *            (request may bypass CORS through the native layer)
 */

export const rt = {
  db: null,
  storage: null,
  files: null,
  http: null,
  log: { info() {}, warn(...a) { console.warn(...a); }, error(...a) { console.error(...a); } },
};

export function configureRuntime(parts) {
  Object.assign(rt, parts);
  return rt;
}

/** Default http: global fetch for both streaming and plain requests. */
export function fetchHttp(fetchImpl = globalThis.fetch.bind(globalThis)) {
  return {
    fetch: fetchImpl,
    async request(url, { method = 'GET', headers = {}, body, timeout = 120000, signal = null } = {}) {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), timeout);
      const cancel = () => ctl.abort(signal?.reason);
      if (signal?.aborted) cancel();
      else signal?.addEventListener?.('abort', cancel, { once: true });
      try {
        const res = await fetchImpl(url, { method, headers, body, signal: ctl.signal });
        const bytes = new Uint8Array(await res.arrayBuffer());
        return { status: res.status, headers: Object.fromEntries(res.headers.entries()), body: bytes };
      } finally {
        clearTimeout(timer);
        signal?.removeEventListener?.('abort', cancel);
      }
    },
  };
}

/** In-memory storage and files, for tests and the browser preview. */
export function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    async get(key) { return data.has(key) ? structuredClone(data.get(key)) : null; },
    async set(key, value) { data.set(key, structuredClone(value)); },
    async remove(key) { data.delete(key); },
  };
}

export function memoryFiles() {
  const data = new Map();
  const mtimes = new Map();
  let tick = 0;
  return {
    async write(path, bytes) { data.set(path, new Uint8Array(bytes)); mtimes.set(path, Date.now() + (tick += 1) / 1000); },
    async read(path) { return data.has(path) ? data.get(path) : null; },
    async remove(path) { data.delete(path); mtimes.delete(path); },
    async exists(path) { return data.has(path); },
    async size(path) { return data.has(path) ? data.get(path).length : 0; },
    async list(dir) {
      const prefix = dir.endsWith('/') ? dir : dir + '/';
      return [...data.entries()].filter(([k]) => k.startsWith(prefix) && !k.slice(prefix.length).includes('/'))
        .map(([k, v]) => ({ name: k.slice(prefix.length), size: v.length, mtime: mtimes.get(k) }));
    },
    url(path) { return `memory://${path}`; },
  };
}
