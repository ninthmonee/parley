/** Model and speech usage events, attribution, budgets and summaries (mirror of services/usage.py). */
import { SpendGuard } from '../core/errors.js';
import { float, int, isDict, round, str } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { addDays, now, parseDate, today } from '../core/time.js';
import * as llm from '../providers/llm.js';
import * as pricing from '../providers/pricing.js';
import * as tts from '../providers/tts.js';
import { loadConfig } from './settings.js';

const PRICED = 'priced=1 AND cost IS NOT NULL';
const LLM = "COALESCE(kind,'llm')<>'tts'";
const TTS = "COALESCE(kind,'llm')='tts'";
const METRIC_SQL = `
    COUNT(*) AS calls,
    COALESCE(SUM(prompt_tokens),0) AS prompt_tokens,
    COALESCE(SUM(cached_tokens),0) AS cached_tokens,
    COALESCE(SUM(completion_tokens),0) AS completion_tokens,
    COALESCE(SUM(total_tokens),0) AS total_tokens,
    COALESCE(SUM(chars),0) AS chars,
    COALESCE(SUM(CASE WHEN ${PRICED} THEN cost ELSE 0 END),0) AS cost,
    COALESCE(SUM(CASE WHEN ${PRICED} AND ${LLM} THEN cost ELSE 0 END),0) AS llm_cost,
    COALESCE(SUM(CASE WHEN ${PRICED} AND ${TTS} THEN cost ELSE 0 END),0) AS tts_cost,
    COALESCE(SUM(CASE WHEN ${PRICED} THEN 1 ELSE 0 END),0) AS priced_calls,
    COALESCE(SUM(CASE WHEN ${PRICED} AND ${LLM} THEN 1 ELSE 0 END),0) AS llm_priced_calls,
    COALESCE(SUM(CASE WHEN ${PRICED} AND ${TTS} THEN 1 ELSE 0 END),0) AS tts_priced_calls,
    COALESCE(SUM(CASE WHEN estimated=1 THEN 1 ELSE 0 END),0) AS estimated_calls,
    COALESCE(SUM(CASE WHEN ${TTS} THEN 1 ELSE 0 END),0) AS tts_calls,
    COALESCE(SUM(CASE WHEN ${LLM} THEN 1 ELSE 0 END),0) AS llm_calls,
    COALESCE(SUM(CASE WHEN COALESCE(status,'ok')='error' THEN 1 ELSE 0 END),0) AS errors,
    COALESCE(SUM(CASE WHEN COALESCE(status,'ok')<>'error' THEN 1 ELSE 0 END),0) AS success_calls,
    COALESCE(SUM(latency_ms),0) AS total_latency_ms,
    COALESCE(MAX(latency_ms),0) AS max_latency_ms,
    COALESCE(SUM(attempts),0) AS attempts
`;
const TOKEN_KEYS = ['prompt_tokens', 'cached_tokens', 'completion_tokens', 'total_tokens', 'chars'];
const ORDER_BY_VOLUME = 'ORDER BY (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC';
const intOr0 = v => { try { return v ? int(v) : 0; } catch { return 0; } };

let requestCounter = 0;
const requestId = () => `m${Date.now().toString(36)}${(requestCounter += 1).toString(36)}`;

/** Persist one provider-reported (or estimated) model or speech call. */
export async function recordUsage(event, conversationId = null, jobId = null) {
  try {
    const cfg = await loadConfig();
    const prompt = intOr0(event.prompt_tokens);
    const completion = intOr0(event.completion_tokens);
    const total = intOr0(event.total_tokens) || prompt + completion;
    const cached = intOr0(event.cached_tokens);
    const chars = intOr0(event.chars);
    const latency = Math.max(0, intOr0(event.latency_ms));
    const status = str(event.status || 'ok').trim().toLowerCase().slice(0, 20) || 'ok';
    const attempts = Math.max(1, intOr0(event.attempts) || 1);
    const kind = event.kind === 'tts' ? 'tts' : 'llm';
    const [amount, price] = kind === 'tts'
      ? pricing.ttsCost(cfg, event.provider, event.model, chars)
      : pricing.cost(cfg, event.provider, event.model, prompt, completion);
    const priced = price.priced && amount !== null ? 1 : 0;
    await rt.db.run(
      `INSERT INTO usage_events(kind, task, conversation_id, job_id, provider, model,
         prompt_tokens, cached_tokens, completion_tokens, total_tokens, chars, cost, priced,
         estimated, latency_ms, status, attempts, request_id, created_at)
         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
      [kind, str(event.task || '').slice(0, 80), conversationId, jobId,
        str(event.provider || '').slice(0, 60), str(event.model || '').slice(0, 160),
        prompt, cached, completion, total, chars, priced ? amount : null, priced,
        event.estimated ? 1 : 0, latency, status, attempts, requestId(), now()],
    );
  } catch (err) {
    rt.log?.warn?.('usage not recorded', event?.task, err);
  }
}

/** Install the recorders and the spend guard (called once when the API starts). */
export function installUsage() {
  const record = (event, meta) => recordUsage(event, meta?.conversationId ?? null, meta?.jobId ?? null);
  llm.usageRecorder.record = record;
  tts.usageRecorder.record = record;
  SpendGuard.check = budgetRefusal;
}

/** Best-effort attribution of one API request to a conversation. */
export async function requestConversationId(path) {
  let m = /^\/api\/conversations\/(\d+)(?:\/|$)/.exec(path || '');
  if (m) return Number(m[1]);
  m = /^\/api\/messages\/(\d+)(?:\/|$)/.exec(path || '');
  if (m) {
    try {
      const row = await rt.db.get('SELECT conversation_id FROM messages WHERE id=?', [Number(m[1])]);
      return row ? row.conversation_id : null;
    } catch {
      return null;
    }
  }
  return null;
}

const rowValue = (row, key, fallback = 0) => (row && row[key] !== undefined && row[key] !== null ? row[key] : fallback);

function costValue(total, pricedCalls, calls) {
  if (pricedCalls) return round(float(total || 0), 6);
  return calls ? null : 0.0;
}

export function finalizeTotals(row) {
  const calls = int(rowValue(row, 'calls'));
  const priced = int(rowValue(row, 'priced_calls'));
  const llmCalls = int(rowValue(row, 'llm_calls'));
  const ttsCalls = int(rowValue(row, 'tts_calls'));
  const llmPriced = int(rowValue(row, 'llm_priced_calls'));
  const ttsPriced = int(rowValue(row, 'tts_priced_calls'));
  const errors = int(rowValue(row, 'errors'));
  const successCalls = int(rowValue(row, 'success_calls', Math.max(0, calls - errors)));
  const totalLatency = int(rowValue(row, 'total_latency_ms'));
  const out = Object.fromEntries(TOKEN_KEYS.map(k => [k, int(rowValue(row, k))]));
  return Object.assign(out, {
    calls,
    cost: costValue(row.cost, priced, calls),
    llm_cost: costValue(row.llm_cost, llmPriced, llmCalls),
    tts_cost: costValue(row.tts_cost, ttsPriced, ttsCalls),
    priced_calls: priced,
    unpriced_calls: calls - priced,
    unpriced: calls - priced,
    estimated_calls: int(row.estimated_calls || 0),
    llm_calls: llmCalls,
    tts_calls: ttsCalls,
    llm_priced_calls: llmPriced,
    tts_priced_calls: ttsPriced,
    errors,
    success_calls: successCalls,
    success_rate: calls ? round(successCalls / calls, 3) : 1.0,
    total_latency_ms: totalLatency,
    avg_latency_ms: calls ? round(totalLatency / calls) : 0,
    max_latency_ms: int(rowValue(row, 'max_latency_ms')),
    attempts: int(rowValue(row, 'attempts', calls)),
  });
}

/** Aggregate already-fetched events (small per-conversation callers). */
export function usageTotals(rows) {
  const agg = {
    calls: 0, prompt_tokens: 0, cached_tokens: 0, completion_tokens: 0, total_tokens: 0, chars: 0, cost: 0,
    llm_cost: 0, tts_cost: 0, priced_calls: 0, llm_priced_calls: 0, tts_priced_calls: 0, estimated_calls: 0,
    tts_calls: 0, llm_calls: 0, errors: 0, success_calls: 0, total_latency_ms: 0, max_latency_ms: 0, attempts: 0,
  };
  for (const r of rows) {
    agg.calls += 1;
    for (const k of TOKEN_KEYS) agg[k] += int(r[k] || 0);
    const kind = str(r.kind || 'llm');
    if (kind === 'tts') agg.tts_calls += 1; else agg.llm_calls += 1;
    if (r.priced && r.cost !== null && r.cost !== undefined) {
      const amount = float(r.cost || 0);
      agg.priced_calls += 1;
      agg.cost += amount;
      if (kind === 'tts') { agg.tts_priced_calls += 1; agg.tts_cost += amount; } else { agg.llm_priced_calls += 1; agg.llm_cost += amount; }
    }
    agg.estimated_calls += int(r.estimated || 0);
    const status = str(rowValue(r, 'status', 'ok') || 'ok');
    const latency = int(rowValue(r, 'latency_ms', 0) || 0);
    agg.errors += status === 'error' ? 1 : 0;
    agg.success_calls += status === 'error' ? 0 : 1;
    agg.total_latency_ms += latency;
    agg.max_latency_ms = Math.max(agg.max_latency_ms, latency);
    agg.attempts += int(rowValue(r, 'attempts', 1) || 1);
  }
  return finalizeTotals(agg);
}

function emptyDay(day) {
  return {
    date: day, calls: 0, prompt_tokens: 0, cached_tokens: 0, completion_tokens: 0, total_tokens: 0, chars: 0,
    cost: 0.0, llm_cost: 0.0, tts_cost: 0.0, priced_calls: 0, unpriced_calls: 0, unpriced: 0, estimated_calls: 0,
    llm_calls: 0, tts_calls: 0, llm_priced_calls: 0, tts_priced_calls: 0, errors: 0, success_calls: 0,
    success_rate: 1.0, total_latency_ms: 0, avg_latency_ms: 0, max_latency_ms: 0, attempts: 0,
  };
}

async function breakdowns(db, where, args) {
  const models = (await db.all(
    `SELECT provider, model, ${METRIC_SQL} FROM usage_events ${where} GROUP BY provider, model ${ORDER_BY_VOLUME}`, args,
  )).map(r => ({ provider: r.provider || '', model: r.model || '', ...finalizeTotals(r) }));
  const tasks = (await db.all(
    `SELECT COALESCE(NULLIF(task,''),'other') AS task, ${METRIC_SQL} FROM usage_events ${where}
     GROUP BY COALESCE(NULLIF(task,''),'other') ${ORDER_BY_VOLUME}`, args,
  )).map(r => ({ task: r.task || 'other', ...finalizeTotals(r) }));
  return [models, tasks];
}

export async function conversationUsage(db, cid) {
  const where = 'WHERE conversation_id=?';
  const out = finalizeTotals(await db.get(`SELECT ${METRIC_SQL} FROM usage_events ${where}`, [cid]));
  const [models, tasks] = await breakdowns(db, where, [cid]);
  out.models = models;
  out.tasks = tasks;
  out.price_note = pricing.PRICE_NOTE + ' ' + pricing.TTS_PRICE_NOTE;
  return out;
}

const money = value => round(value, 2).toFixed(2);

/** Why a paid call must not be made now, or null (see SpendGuard). */
export async function budgetRefusal(cfg, kind) {
  if (!cfg.budget_hard_stop) return null;
  let budget;
  try {
    budget = await budgetSummary(rt.db, cfg);
  } catch {
    return null; // never block practice because the ledger could not be read
  }
  const what = kind === 'llm' ? '模型' : '语音';
  if (budget.daily_over) {
    return `今天的花费已达到每日预算（${money(budget.daily_spend)} / ${money(budget.daily_limit)} 元），`
      + `已暂停调用付费${what}。明天会自动恢复；也可以在设置里调高预算或关闭“超出预算后停止”。`;
  }
  if (budget.monthly_over) {
    return `本月花费已达到每月预算（${money(budget.monthly_spend)} / ${money(budget.monthly_limit)} 元），`
      + `已暂停调用付费${what}。下个月会自动恢复；也可以在设置里调高预算或关闭“超出预算后停止”。`;
  }
  return null;
}

const nonNegative = value => { try { return Math.max(0.0, float(value || 0)); } catch { return 0.0; } };

export async function budgetSummary(db, cfg = null) {
  cfg = isDict(cfg) ? cfg : await loadConfig();
  const day = today();
  const monthSince = day.slice(0, 8) + '01';
  const spend = async since => {
    const row = await db.get(
      `SELECT COALESCE(SUM(CASE WHEN ${PRICED} THEN cost ELSE 0 END),0) AS cost, COUNT(*) AS calls
       FROM usage_events WHERE created_at>=?`, [since],
    );
    return [round(float(row.cost || 0), 6), int(row.calls || 0)];
  };
  const [dailySpend, dailyCalls] = await spend(day);
  const [monthlySpend, monthlyCalls] = await spend(monthSince);
  const dailyLimit = nonNegative(cfg.budget_daily);
  const monthlyLimit = nonNegative(cfg.budget_monthly);
  let alertPct;
  try { alertPct = Math.max(50, Math.min(100, int(cfg.budget_alert_pct || 80))); } catch { alertPct = 80; }
  const d = parseDate(day);
  const daysInMonth = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  const projected = round(monthlySpend / Math.max(1, d.getDate()) * daysInMonth, 6);
  const pct = (value, limit) => (limit > 0 ? round(value / limit * 100, 1) : null);
  const dailyPct = pct(dailySpend, dailyLimit);
  const monthlyPct = pct(monthlySpend, monthlyLimit);
  return {
    configured: dailyLimit > 0 || monthlyLimit > 0,
    daily_limit: dailyLimit,
    monthly_limit: monthlyLimit,
    alert_pct: alertPct,
    daily_spend: dailySpend,
    monthly_spend: monthlySpend,
    daily_calls: dailyCalls,
    monthly_calls: monthlyCalls,
    daily_pct: dailyPct,
    monthly_pct: monthlyPct,
    daily_over: dailyLimit > 0 && dailySpend >= dailyLimit,
    monthly_over: monthlyLimit > 0 && monthlySpend >= monthlyLimit,
    hard_stop: Boolean(cfg.budget_hard_stop),
    daily_alert: dailyPct !== null && dailyPct >= alertPct,
    monthly_alert: monthlyPct !== null && monthlyPct >= alertPct,
    projected_month: projected,
    projected_over: monthlyLimit > 0 && projected >= monthlyLimit,
  };
}

async function scenarioTitles(db, ids, extraCols = '') {
  if (!ids.length) return new Map();
  const marks = ids.map(() => '?').join(',');
  const rows = await db.all(
    `SELECT c.id${extraCols}, s.data FROM conversations c JOIN scenarios s ON s.id=c.scenario_id WHERE c.id IN (${marks})`, ids,
  );
  return new Map(rows.map(r => [r.id, r]));
}

export async function usageSummary(db, days = 30, cfg = null) {
  const since = !days ? '' : addDays(today(), -Math.max(0, days - 1));
  const [where, args] = since ? ['WHERE created_at>=?', [since]] : ['', []];
  const totals = finalizeTotals(await db.get(`SELECT ${METRIC_SQL} FROM usage_events ${where}`, args));
  const [models, tasks] = await breakdowns(db, where, args);

  const daily = new Map();
  for (const r of await db.all(
    `SELECT substr(created_at,1,10) AS day, ${METRIC_SQL} FROM usage_events ${where} GROUP BY substr(created_at,1,10)`, args,
  )) {
    const item = { ...emptyDay(r.day || ''), ...finalizeTotals(r), date: r.day || '' };
    daily.set(item.date, item);
  }
  let byDay = [];
  if (days) {
    const start = addDays(today(), -Math.max(0, days - 1));
    for (let i = 0; i < days; i += 1) {
      const key = addDays(start, i);
      byDay.push(daily.get(key) ?? emptyDay(key));
    }
  } else {
    byDay = [...daily.keys()].sort().map(k => daily.get(k));
  }

  const recent = (await db.all(`SELECT * FROM usage_events ${where} ORDER BY id DESC LIMIT 20`, args)).map(r => ({
    id: r.id, task: r.task, conversation_id: r.conversation_id, job_id: r.job_id,
    provider: r.provider, model: r.model, prompt_tokens: r.prompt_tokens,
    completion_tokens: r.completion_tokens, total_tokens: r.total_tokens, chars: r.chars, kind: r.kind,
    cost: r.priced && r.cost !== null ? float(r.cost) : null,
    priced: Boolean(r.priced), estimated: Boolean(r.estimated), created_at: r.created_at,
    latency_ms: int(r.latency_ms || 0), status: r.status || 'ok', attempts: int(r.attempts || 1),
  }));
  const titles = await scenarioTitles(db, recent.filter(r => r.conversation_id).map(r => r.conversation_id));
  for (const r of recent) {
    const row = titles.get(r.conversation_id);
    if (row) {
      const sc = JSON.parse(row.data);
      Object.assign(r, { title: sc.title ?? null, title_zh: sc.title_zh ?? null });
    }
  }

  const convWhere = where ? where + ' AND conversation_id IS NOT NULL' : 'WHERE conversation_id IS NOT NULL';
  const top = (await db.all(
    `SELECT conversation_id, ${METRIC_SQL} FROM usage_events ${convWhere}
     GROUP BY conversation_id
     ORDER BY COALESCE(SUM(CASE WHEN ${PRICED} THEN cost ELSE 0 END),0) DESC,
              (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC
     LIMIT 8`, args,
  )).map(r => ({ conversation_id: r.conversation_id, ...finalizeTotals(r) }));
  const info = await scenarioTitles(db, top.map(c => c.conversation_id), ', c.day, c.status');
  for (const c of top) {
    const row = info.get(c.conversation_id);
    if (row) {
      const sc = JSON.parse(row.data);
      Object.assign(c, { title: sc.title ?? null, title_zh: sc.title_zh ?? null, day: row.day, status: row.status });
    }
  }
  return {
    days, since, currency: 'CNY', totals, by_model: models, by_task: tasks, by_day: byDay,
    recent, top_conversations: top, budget: await budgetSummary(db, cfg),
    price_note: pricing.PRICE_NOTE + ' ' + pricing.TTS_PRICE_NOTE,
  };
}
