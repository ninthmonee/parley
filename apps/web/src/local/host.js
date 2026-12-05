/**
 * Starts the local back end and routes the page's /api requests to it.
 * After startLocal() the existing front end (fetch to the api routes, streaming
 * replies, file uploads) works unchanged with no server anywhere.
 */
import { CapacitorHttp } from '@capacitor/core';
import { Preferences } from '@capacitor/preferences';
import { Database, startLocalApi } from '@parley/local-api';
import { NATIVE } from './mode.js';

const realFetch = window.fetch.bind(window);

/* ---------- SQLite in a worker */
function dbWorker() {
  const worker = new Worker(new URL('./db.worker.js', import.meta.url), { type: 'module' });
  let next = 0;
  const waiting = new Map();
  worker.onmessage = ({ data }) => {
    const p = waiting.get(data.id);
    if (!p) return;
    waiting.delete(data.id);
    if (data.ok) p.resolve(data.value); else p.reject(new Error(data.error));
  };
  worker.onerror = e => {
    for (const p of waiting.values()) p.reject(new Error(e.message || '数据库线程出错'));
    waiting.clear();
  };
  const call = (op, args = {}, transfer = []) => new Promise((resolve, reject) => {
    const id = (next += 1);
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, op, ...args }, transfer);
  });
  const driver = h => ({
    exec: sql => call('exec', { h, sql }),
    all: (sql, params) => call('all', { h, sql, params }),
    run: (sql, params) => call('run', { h, sql, params }),
    exportBytes: () => call('exportBytes', { h }),
    importBytes: bytes => { const copy = bytes.slice(); return call('importBytes', { bytes: copy }, [copy.buffer]); },
    close: () => call('close', { h }),
  });
  return { call, driver };
}

/* ---------- settings (API keys stay out of the database and its backups) */
const storage = NATIVE ? {
  async get(key) { const { value } = await Preferences.get({ key: 'parley.' + key }); return value ? JSON.parse(value) : null; },
  async set(key, value) { await Preferences.set({ key: 'parley.' + key, value: JSON.stringify(value) }); },
  async remove(key) { await Preferences.remove({ key: 'parley.' + key }); },
} : {
  async get(key) { const v = localStorage.getItem('parley.local.' + key); return v ? JSON.parse(v) : null; },
  async set(key, value) { localStorage.setItem('parley.local.' + key, JSON.stringify(value)); },
  async remove(key) { localStorage.removeItem('parley.local.' + key); },
};

/* ---------- files (recordings, voice cache, safety backups) in the origin-private file system */
function opfsFiles(rootName = 'parley-files') {
  let rootPromise = null;
  const root = () => (rootPromise ||= navigator.storage.getDirectory().then(d => d.getDirectoryHandle(rootName, { create: true })));
  const parts = path => String(path).split('/').filter(Boolean);
  async function dir(segments, create) {
    let d = await root();
    for (const s of segments) d = await d.getDirectoryHandle(s, { create });
    return d;
  }
  async function file(path, create = false) {
    const segs = parts(path);
    const name = segs.pop();
    return (await dir(segs, create)).getFileHandle(name, { create });
  }
  return {
    async write(path, bytes) {
      const handle = await file(path, true);
      const w = await handle.createWritable();
      await w.write(bytes);
      await w.close();
    },
    async read(path) {
      try { return new Uint8Array(await (await (await file(path)).getFile()).arrayBuffer()); } catch { return null; }
    },
    async remove(path) {
      const segs = parts(path);
      const name = segs.pop();
      try { await (await dir(segs, false)).removeEntry(name); } catch { /* already gone */ }
    },
    async exists(path) { try { await file(path); return true; } catch { return false; } },
    async size(path) { try { return (await (await file(path)).getFile()).size; } catch { return 0; } },
    async list(path) {
      const out = [];
      try {
        for await (const [name, handle] of (await dir(parts(path), false)).entries()) {
          if (handle.kind !== 'file') continue;
          const f = await handle.getFile();
          out.push({ name, size: f.size, mtime: f.lastModified });
        }
      } catch { /* no such folder yet */ }
      return out;
    },
    url: path => path,
  };
}

/* ---------- network: fetch for streaming; the native HTTP stack (no CORS) for plain calls on the phone */
function base64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
  return out;
}

function bytesToBase64(bytes) {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(bin);
}

function abortFailure(signal) {
  return signal?.reason instanceof Error
    ? signal.reason
    : new DOMException('The operation was aborted.', 'AbortError');
}

/* The local API is an in-page promise, not a browser fetch. Race it against the
   Request's signal so callers stop waiting even when the work cannot be killed. */
function abortable(promise, signal) {
  if (!signal) return promise;
  if (signal.aborted) return Promise.reject(abortFailure(signal));
  return new Promise((resolve, reject) => {
    const onAbort = () => reject(abortFailure(signal));
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      value => { signal.removeEventListener('abort', onAbort); resolve(value); },
      err => { signal.removeEventListener('abort', onAbort); reject(err); },
    );
  });
}

const http = {
  native: NATIVE,
  fetch: realFetch,
  async request(url, { method = 'GET', headers = {}, body, timeout = 120000, signal = null } = {}) {
    if (NATIVE) {
      if (signal?.aborted) throw abortFailure(signal);
      let data = body;
      let dataType;
      if (body instanceof Uint8Array || body instanceof ArrayBuffer) {
        data = bytesToBase64(body instanceof Uint8Array ? body : new Uint8Array(body));
        dataType = 'file';
      } else if (body !== undefined && typeof body !== 'string') {
        data = JSON.stringify(body);
      }
      const req = CapacitorHttp.request({
        url, method, headers, data, dataType, responseType: 'arraybuffer',
        connectTimeout: Math.min(timeout, 30000), readTimeout: timeout, disableRedirects: false,
      });
      // CapacitorHttp has no cancel API; stop waiting here, and let the native
      // request finish harmlessly in the background if the page leaves.
      const res = await abortable(req, signal);
      const lower = Object.fromEntries(Object.entries(res.headers || {}).map(([k, v]) => [k.toLowerCase(), String(v)]));
      let bytes;
      if (typeof res.data === 'string') {
        try { bytes = base64ToBytes(res.data); } catch { bytes = new TextEncoder().encode(res.data); }
      } else if (res.data instanceof ArrayBuffer) bytes = new Uint8Array(res.data);
      else bytes = new TextEncoder().encode(res.data == null ? '' : JSON.stringify(res.data));
      return { status: res.status, headers: lower, body: bytes };
    }
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeout);
    const cancel = () => ctl.abort(signal?.reason);
    if (signal?.aborted) cancel();
    else signal?.addEventListener?.('abort', cancel, { once: true });
    try {
      const res = await realFetch(url, { method, headers, body, signal: ctl.signal });
      return { status: res.status, headers: Object.fromEntries(res.headers.entries()), body: new Uint8Array(await res.arrayBuffer()) };
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener?.('abort', cancel);
    }
  },
};

let started = null;

/** Boot the local back end once and send every same-origin /api request to it. */
export function startLocal() {
  started ||= (async () => {
    const { call, driver } = dbWorker();
    const info = await call('init');
    try { await navigator.storage?.persist?.(); } catch { /* best effort */ }
    const { handle } = await startLocalApi({
      driver: driver('main'),
      storage,
      files: opfsFiles(),
      http,
      openBytes: async bytes => {
        const copy = bytes.slice();
        const h = await call('openBytes', { bytes: copy }, [copy.buffer]);
        return new Database(driver(h));
      },
      log: console,
    });
    window.fetch = (input, init) => {
      const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href);
      if (url.origin === location.origin && url.pathname.startsWith('/api/')) {
        const request = new Request(url, init ?? (input instanceof Request ? input : undefined));
        return abortable(handle(request), request.signal);
      }
      return realFetch(input, init);
    };
    window.__parleyLocal = { info, handle };
    return info;
  })();
  return started;
}
