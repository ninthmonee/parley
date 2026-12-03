/**
 * Replays test/trace/steps.json (the same requests tools/trace.py sent to the
 * desktop FastAPI server) and checks every response against expected.json.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { memoryFiles, memoryStorage } from '../src/core/runtime.js';
import { setClock } from '../src/core/time.js';
import { nodeDriver, openNodeBytes } from '../src/db/node-driver.js';
import { startLocalApi } from '../src/index.js';
import { settleJob } from '../src/services/scenarios.js';

const steps = JSON.parse(readFileSync(new URL('./trace/steps.json', import.meta.url)));
const expected = JSON.parse(readFileSync(new URL('./trace/expected.json', import.meta.url)));

// Values that legitimately differ between two runs or two platforms.
const IGNORE_KEYS = new Set([
  'latency_ms', 'avg_latency_ms', 'max_latency_ms', 'total_latency_ms', 'elapsed_seconds', 'version',
  'safety_backup', 'audio_url_token',
]);
const IGNORE_PATHS = [/\.tts_presets\.browser\.label$/, /\.asr_presets\.browser\.label$/];
const RANDOM_ID = /^[0-9a-f]{16}$/;

function lookup(path, saved) {
  const [name, ...parts] = path.split('.');
  let value = saved[name];
  for (const part of parts) value = Array.isArray(value) ? value.at(Number(part)) : value[part];
  return value;
}

function resolve(value, saved) {
  if (typeof value === 'string') {
    const whole = /^\$\{([^}]+)\}$/.exec(value);
    if (whole) return lookup(whole[1], saved);
    return value.replace(/\$\{([^}]+)\}/g, (_, p) => String(lookup(p, saved)));
  }
  if (Array.isArray(value)) return value.map(v => resolve(v, saved));
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, resolve(v, saved)]));
  return value;
}

function normalise(value, path = '', jobIds = null) {
  if (Array.isArray(value)) return value.map((v, i) => normalise(v, `${path}.${i}`, jobIds));
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      const p = `${path}.${k}`;
      if (IGNORE_KEYS.has(k) || IGNORE_PATHS.some(re => re.test(p))) continue;
      if (k === 'id' && typeof v === 'string' && RANDOM_ID.test(v)) continue;
      out[k] = normalise(v, p, jobIds);
    }
    return out;
  }
  if (typeof value === 'number' && !Number.isInteger(value)) return Math.round(value * 1e9) / 1e9;
  // Deliberate wording change on the phone: there is no browser, only the system recogniser/voice.
  if (typeof value === 'string') return value.replaceAll('浏览器自带', '系统自带');
  return value;
}

async function bodyOf(res) {
  const type = res.headers.get('content-type') || '';
  if (type.includes('event-stream')) {
    const text = await res.text();
    return text.split('\n\n').filter(c => c.startsWith('data:')).map(c => JSON.parse(c.slice(5)));
  }
  if (type.includes('json')) return res.json();
  return { content_type: type.split(';')[0], bytes: (await res.arrayBuffer()).byteLength };
}

test('every response matches the desktop server', async t => {
  setClock(() => new Date('2026-12-01T09:00:00'));
  const { handle } = await startLocalApi({
    driver: nodeDriver(':memory:'), storage: memoryStorage(), files: memoryFiles(), openBytes: openNodeBytes,
    log: { warn() {}, info() {}, error() {} },
  });
  const saved = {};
  let failures = 0;
  for (let index = 0; index < steps.length; index += 1) {
    const step = steps[index];
    if (step.clock) { const at = step.clock; setClock(() => new Date(at)); continue; }
    if (step.wait_job) { await settleJob(resolve(step.wait_job, saved)); continue; }
    if (expected[index]?.unresolved) continue;
    const [method, path, body] = resolve(step.req, saved);
    const res = await handle(new Request('http://local' + path, {
      method, headers: { 'Content-Type': 'application/json' }, body: body === null ? undefined : JSON.stringify(body),
    }));
    const actual = { status: res.status, body: await bodyOf(res) };
    if (step.save) saved[step.save] = actual.body;
    const want = expected[index];
    if (step.compare === false) continue;
    try {
      assert.deepStrictEqual(normalise(actual, '', true), normalise(want, '', true));
    } catch (err) {
      failures += 1;
      t.diagnostic(`step ${index} ${method} ${path}`);
      if (failures <= 12) t.diagnostic(err.message.slice(0, 2500));
    }
  }
  assert.equal(failures, 0, `${failures} responses differ`);
});
