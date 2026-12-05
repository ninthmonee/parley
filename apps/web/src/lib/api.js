import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

export async function api(path, body, { signal } = {}) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  let res;
  try { res = await fetch(path, { ...opt, signal }); }
  catch (err) {
    if (signal?.aborted || err?.name === 'AbortError') throw err;
    throw new Error('连不上 Parley 服务。请确认终端里的 ./parley dev 或 ./parley start 还在运行。');
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && data.auth) signedOut();
  if (!res.ok) {
    const id = res.headers.get('x-request-id');
    const fallback = `请求失败（${res.status}${res.status >= 500 && id ? `，编号 ${id}` : ''}）`;
    throw new Error(data.error || fallback);
  }
  return data;
}

/* The session expired or another tab signed out: the app shows the sign-in page. */
export function signedOut() { window.dispatchEvent(new Event('parley:signed-out')); }

/* Forget every cached response (used when the signed-in user changes). */
export function resetQueries() { cache.clear(); emit(); }

/* ---------- tiny stale-while-revalidate cache: pages render instantly from cache, then refresh */

const cache = new Map(); // key -> { data, error, loading, promise }
const listeners = new Set();
const emit = () => listeners.forEach(l => l());
const entry = key => cache.get(key) || { data: undefined, error: null, loading: false };

function load(key, fetcher) {
  const cur = entry(key);
  if (cur.promise) return cur.promise;
  const promise = fetcher()
    .then(data => { cache.set(key, { data, error: null, loading: false }); emit(); return data; })
    .catch(error => { cache.set(key, { ...entry(key), error, loading: false, promise: null }); emit(); throw error; });
  cache.set(key, { ...cur, loading: true, promise });
  emit();
  return promise;
}

export function useQuery(key, fetcher = () => api(key), { revalidate = true } = {}) {
  const snapshot = useSyncExternalStore(cb => { listeners.add(cb); return () => listeners.delete(cb); }, () => cache.get(key));
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  useEffect(() => {
    if (!key) return;
    const cur = cache.get(key);
    if (!cur || (revalidate && !cur.loading)) load(key, () => fetchRef.current()).catch(() => {});
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const reload = useCallback(() => load(key, () => fetchRef.current()), [key]);
  const s = snapshot || { data: undefined, error: null, loading: !!key };
  return { data: s.data, error: s.error, loading: s.loading, reload };
}

export function setQuery(key, data) {
  cache.set(key, { data: typeof data === 'function' ? data(entry(key).data) : data, error: null, loading: false });
  emit();
}

/* Mark cached responses stale so the next visit refetches; keeps current data on screen meanwhile. */
export function invalidate(...prefixes) {
  for (const key of [...cache.keys()]) {
    if (prefixes.length === 0 || prefixes.some(p => key.startsWith(p))) {
      const cur = cache.get(key);
      if (cur && !cur.loading) cache.set(key, { ...cur, stale: true });
      load(key, () => api(key)).catch(() => {});
    }
  }
}

/* Streams the partner's reply (server-sent events over a POST).
   The server sends only the new text in each delta; onEvent gets the reply so far in ev.text.
   Pass an AbortSignal to stop listening (e.g. when the page is left). */
export async function streamSay(cid, text, onEvent, signal) {
  const res = await fetch(`/api/conversations/${cid}/say`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }), signal,
  });
  if (!res.ok) { const d = await res.json().catch(() => ({})); if (res.status === 401 && d.auth) signedOut(); throw new Error(d.error || '发送失败'); }
  const reader = res.body.getReader(), dec = new TextDecoder();
  let buf = '', sofar = '', finished = false;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const parts = buf.split('\n\n');
    buf = parts.pop();
    for (const part of parts) {
      if (!part.startsWith('data:')) continue;
      const ev = JSON.parse(part.slice(5));
      if (ev.type === 'error') throw new Error(ev.message);
      if (ev.type === 'delta') { sofar += ev.delta ?? ''; ev.text = ev.text ?? sofar; }
      if (ev.type === 'done') finished = true;
      onEvent(ev);
    }
  }
  if (!finished) throw new Error('连接中断，对方的回复没有收完。你的话已放回输入框，可以重新发送。');
}

/* Runs an async action with a pending flag. */
export function useAction(fn) {
  const [pending, setPending] = useState(false);
  const run = useCallback(async (...args) => {
    setPending(true);
    try { return await fn(...args); } finally { setPending(false); }
  }, [fn]);
  return [run, pending];
}
