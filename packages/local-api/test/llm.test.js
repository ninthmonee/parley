import test from 'node:test';
import assert from 'node:assert/strict';
import { configureRuntime, fetchHttp } from '../src/core/runtime.js';
import * as llm from '../src/providers/llm.js';

llm.timing.sleep = async () => {};
const cfg = { provider: 'deepseek', base_url: 'https://x.test/v1', api_key: 'k', model: 'm' };

function sse(chunks, headers = { 'Content-Type': 'text/event-stream' }) {
  const enc = new TextEncoder();
  return new Response(new ReadableStream({
    start(c) { for (const s of chunks) c.enqueue(enc.encode(s)); c.close(); },
  }), { status: 200, headers });
}

test('complete retries on 503 then records usage', async () => {
  let calls = 0; const events = [];
  configureRuntime({ http: fetchHttp(async (url, init) => {
    calls += 1;
    assert.equal(url, 'https://x.test/v1/chat/completions');
    assert.equal(init.headers.Authorization, 'Bearer k');
    if (calls === 1) return new Response('busy', { status: 503 });
    return Response.json({ choices: [{ message: { content: 'hi' } }], usage: { prompt_tokens: 3, completion_tokens: 2 } });
  }) });
  llm.usageRecorder.record = (e, meta) => events.push([e, meta]);
  assert.equal(await llm.complete(cfg, [{ role: 'user', content: 'x' }], { task: 't', usage: { conversationId: 7 } }), 'hi');
  assert.equal(calls, 2);
  assert.equal(events[0][0].total_tokens, 5);
  assert.equal(events[0][0].attempts, 2);
  assert.deepEqual(events[0][1], { conversationId: 7 });
  llm.usageRecorder.record = null;
});

test('401 is not retried and carries the hint', async () => {
  let calls = 0;
  configureRuntime({ http: fetchHttp(async () => { calls += 1; return new Response('no', { status: 401 }); }) });
  await assert.rejects(llm.complete(cfg, []), /返回 401。API key 无效/);
  assert.equal(calls, 1);
});

test('json mode drops response_format on 400', async () => {
  const bodies = [];
  configureRuntime({ http: fetchHttp(async (url, init) => {
    const b = JSON.parse(init.body); bodies.push(b);
    if (b.response_format) return new Response('bad', { status: 400 });
    return Response.json({ choices: [{ message: { content: '```json\n{"a":1}\n```' } }] });
  }) });
  assert.deepEqual(await llm.completeJson(cfg, []), { a: 1 });
  assert.equal(bodies.length, 2);
});

test('stream parses SSE split across chunks and reports usage', async () => {
  const events = [];
  llm.usageRecorder.record = e => events.push(e);
  configureRuntime({ http: fetchHttp(async () => sse([
    'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\nda',
    'ta: {"choices":[{"delta":{"content":"lo"}}]}\n\n',
    'data: {"choices":[],"usage":{"prompt_tokens":4,"completion_tokens":2}}\n\ndata: [DONE]\n\n',
  ])) });
  const out = [];
  for await (const p of llm.stream(cfg, [])) out.push(p);
  assert.equal(out.join(''), 'Hello');
  assert.equal(events[0].total_tokens, 6);
  llm.usageRecorder.record = null;
});

test('demo provider streams words', async () => {
  const out = [];
  for await (const p of llm.stream({ provider: 'demo' }, [{ role: 'user', content: 'a' }], { task: 'roleplay' })) out.push(p);
  assert.ok(out.length > 1);
});

test('extractJson', () => {
  assert.deepEqual(llm.extractJson('<think>x</think> sure {"b": 2} done'), { b: 2 });
  assert.throws(() => llm.extractJson('[1]'));
});
