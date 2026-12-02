import test from 'node:test';
import assert from 'node:assert/strict';
import { freshRuntime } from './helpers.js';
import * as settings from '../src/services/settings.js';
import * as usage from '../src/services/usage.js';
import { SpendGuard } from '../src/core/errors.js';
import * as llm from '../src/providers/llm.js';

test('keys are kept per host and never leak to another service', async () => {
  await freshRuntime();
  let pub = await settings.updateConfig({ provider: 'deepseek', base_url: 'https://api.deepseek.com', api_key: 'sk-1234567890abcd' });
  assert.equal(pub.api_key_set, true);
  assert.equal(pub.api_key_hint, 'sk-…abcd');
  assert.equal('api_keys' in pub, false);
  pub = await settings.updateConfig({ provider: 'openai', base_url: 'https://api.openai.com/v1' });
  assert.equal(pub.api_key_set, false);
  pub = await settings.updateConfig({ provider: 'deepseek', base_url: 'https://api.deepseek.com' });
  assert.equal(pub.api_key_set, true);
  const cfg = await settings.loadConfig();
  assert.deepEqual(cfg.api_keys, { 'api.deepseek.com': 'sk-1234567890abcd' });
});

test('legacy saved settings migrate the single key and the old voice default', () => {
  const cfg = settings.mergeConfig({ api_key: 'k', base_url: 'https://api.x.com/v1', tts_provider: 'browser', profile: { name: 'T' } });
  assert.equal(cfg.api_key, 'k');
  assert.equal(cfg.tts_provider, 'deepseek');
  assert.equal(cfg.profile.name, 'T');
  assert.equal(cfg.profile.job, '');
});

test('validation clamps values and rejects bad extra JSON', async () => {
  await freshRuntime();
  const pub = await settings.updateConfig({ rate: '9', daily_work: 0, daily_life: 0, plan_minutes: '15', budget_daily: '1.239', level: 'Z' });
  assert.equal(pub.rate, 1.4);
  assert.equal(pub.daily_work, 1);
  assert.equal(pub.plan_minutes, 20);
  assert.equal(pub.budget_daily, 1.24);
  assert.equal(pub.level, 'B1');
  await assert.rejects(settings.updateConfig({ extra: '[1]' }), /JSON 对象/);
  await assert.rejects(settings.updateConfig({ provider: 'nope' }), /未知的服务商/);
});

test('usage is recorded, summarised and enforces the hard budget', async () => {
  const db = await freshRuntime({ config: { budget_daily: 0.001, budget_hard_stop: true } });
  usage.installUsage();
  await usage.recordUsage({ provider: 'deepseek', model: 'deepseek-flash', task: 'roleplay', prompt_tokens: 1000, completion_tokens: 500, latency_ms: 300 }, null);
  await usage.recordUsage({ kind: 'tts', provider: 'doubao', model: 'doubao-seed-tts-3.0', chars: 100 });
  await usage.recordUsage({ provider: 'custom', model: 'x', prompt_tokens: 5, status: 'error' });
  const s = await usage.usageSummary(db, 7);
  assert.equal(s.totals.calls, 3);
  assert.equal(s.totals.priced_calls, 2);
  assert.equal(s.totals.errors, 1);
  assert.equal(s.totals.llm_cost, 0.0035);
  assert.equal(s.by_day.length, 7);
  assert.equal(s.by_day[6].date, '2026-12-02');
  assert.equal(s.budget.daily_over, true);
  const cfg = await settings.loadConfig();
  await assert.rejects(llm.complete({ ...cfg, provider: 'deepseek', base_url: 'https://x' }, []), e => e.status === 402);
  SpendGuard.check = null;
  llm.usageRecorder.record = null;
});
