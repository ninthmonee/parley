import test from 'node:test';
import assert from 'node:assert/strict';
import { startLocalApi } from '../src/index.js';
import { memoryFiles, memoryStorage } from '../src/core/runtime.js';
import { setClock } from '../src/core/time.js';
import { nodeDriver, openNodeBytes } from '../src/db/node-driver.js';
import { settleJob } from '../src/services/scenarios.js';

async function boot({ http } = {}) {
  setClock(() => new Date('2026-12-02T10:00:00'));
  const { handle } = await startLocalApi({
    driver: nodeDriver(':memory:'), storage: memoryStorage(), files: memoryFiles(), http, openBytes: openNodeBytes, log: { warn() {}, error: console.error, info() {} },
  });
  const raw = async (method, path, body, signal) => {
    const res = await handle(new Request('http://local' + path, {
      method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body), signal,
    }));
    const type = res.headers.get('content-type') || '';
    const data = type.includes('json') ? await res.json() : await res.text();
    return { status: res.status, data };
  };
  const call = (method, path, body) => raw(method, path, body);
  call.raw = raw;
  return call;
}

test('cancelling speech recognition aborts the upstream request', async () => {
  let markStarted;
  const started = new Promise(resolve => { markStarted = resolve; });
  const seen = {};
  const call = await boot({
    http: {
      fetch: globalThis.fetch,
      request(_url, { signal } = {}) {
        seen.signal = signal;
        markStarted();
        return new Promise((resolve, reject) => {
          signal?.addEventListener('abort', () => {
            seen.aborted = true;
            reject(new DOMException('The operation was aborted.', 'AbortError'));
          }, { once: true });
        });
      },
    },
  });
  let r = await call('POST', '/api/settings', { asr_provider: 'siliconflow', asr_api_key: 'test-key' });
  assert.equal(r.status, 200, JSON.stringify(r.data));

  const ctl = new AbortController();
  const pending = call.raw('POST', '/api/asr', { audio_base64: 'MTIzNA==', mime: 'audio/webm' }, ctl.signal);
  await started;
  assert.ok(seen.signal instanceof AbortSignal);
  ctl.abort();
  r = await pending;
  assert.equal(r.status, 499);
  assert.equal(seen.aborted, true);
});

test('a whole practice day works end to end in demo mode', async () => {
  const call = await boot();
  let r = await call('POST', '/api/settings', { listening_mode: 'off', provider: 'demo' });
  assert.equal(r.status, 200, JSON.stringify(r.data));
  r = await call('POST', '/api/today/generate/async', {});
  assert.equal(r.status, 200, JSON.stringify(r.data));
  await settleJob(r.data.id);
  r = await call('GET', `/api/jobs/${r.data.id}`);
  assert.equal(r.data.status, 'done', JSON.stringify(r.data));
  r = await call('GET', '/api/today');
  assert.equal(r.status, 200, JSON.stringify(r.data));
  assert.equal(r.data.scenarios.length, 6);
  const sid = r.data.scenarios[0].id;
  r = await call('POST', '/api/conversations', { scenario_id: sid });
  const cid = r.data.id;
  r = await call('POST', `/api/conversations/${cid}/say`, { text: 'Yesterday I go to the office and I am agree with you.' });
  assert.equal(r.status, 200);
  const events = r.data.split('\n\n').filter(Boolean).map(l => JSON.parse(l.slice(5)));
  assert.equal(events[0].type, 'user');
  assert.equal(events.at(-1).type, 'done');
  r = await call('POST', `/api/messages/${events[0].id}/check`);
  assert.equal(r.data.ok, false, JSON.stringify(r.data));
  r = await call('POST', `/api/conversations/${cid}/say`, { text: 'What if we split it into two phases?' });
  r = await call('POST', `/api/conversations/${cid}/finish`);
  assert.equal(r.status, 200, JSON.stringify(r.data));
  assert.equal(r.data.status, 'done');
  assert.ok(r.data.debrief.corrections.length >= 1);
  r = await call('GET', `/api/conversations/${cid}`);
  assert.equal(r.status, 200, JSON.stringify(r.data));
  setClock(() => new Date('2026-12-03T10:00:00'));
  r = await call('GET', '/api/review');
  assert.equal(r.status, 200, JSON.stringify(r.data));
  assert.ok(r.data.items.length >= 1);
  const item = r.data.items[0];
  r = await call('POST', '/api/review/check', { id: item.id, mode: item.review.mode, answer: item.review.reference });
  assert.equal(r.data.verdict, 'correct', JSON.stringify(r.data));
  r = await call('POST', '/api/review/rate', { id: item.id, result: 'good' });
  assert.equal(r.status, 200, JSON.stringify(r.data));
  for (const path of ['/api/stats', '/api/history', '/api/calendar', '/api/usage/summary?days=7', '/api/grammar', '/api/series', '/api/challenges', '/api/items?q=agree', '/api/today/plan?minutes=20', '/api/recordings']) {
    r = await call('GET', path);
    assert.equal(r.status, 200, path + ' ' + JSON.stringify(r.data));
  }
  r = await call('POST', '/api/grammar/drill', { topic: 'mix' });
  assert.equal(r.status, 200, JSON.stringify(r.data));
  r = await call('POST', `/api/grammar/sessions/${r.data.id}/check`, { index: 0, answer: 'wrong answer' });
  assert.equal(r.status, 200, JSON.stringify(r.data));
  r = await call('POST', '/api/series', { premise_key: 'startup' });
  assert.ok([200, 400].includes(r.status), JSON.stringify(r.data));
  r = await call('GET', '/api/nope');
  assert.equal(r.status, 404);
  r = await call('GET', '/api/conversations/abc');
  assert.equal(r.status, 422);
});
