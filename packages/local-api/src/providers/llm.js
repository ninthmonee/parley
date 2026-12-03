/**
 * Model access (mirror of providers/llm.py): every provider through the
 * OpenAI-compatible Chat Completions format, plus the offline "demo" model.
 *
 * Python attributed usage to the current request with a ContextVar. Here each
 * call carries `usage: { conversationId, jobId }` in its options and the
 * recorder installed by services/usage.js stores the event.
 */
import { SpendGuard, UpstreamError } from '../core/errors.js';
import { int, isDict, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { respond as demoRespond } from '../content/demo.js';

export const PRESETS = {
  demo: { label: '演示模式（无需 API）', base_url: '', model: 'demo' },
  deepseek: { label: 'DeepSeek', base_url: 'https://api.deepseek.com', model: 'deepseek-flash' },
  openai: { label: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  qwen: { label: '通义千问 DashScope', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  moonshot: { label: 'Kimi / Moonshot', base_url: 'https://api.moonshot.cn/v1', model: 'kimi-latest' },
  zhipu: { label: '智谱 GLM', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-flash' },
  siliconflow: { label: '硅基流动 SiliconFlow', base_url: 'https://api.siliconflow.cn/v1', model: 'deepseek-ai/DeepSeek-V3' },
  openrouter: { label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1', model: 'deepseek/deepseek-chat' },
  ollama: { label: 'Ollama（本机模型）', base_url: 'http://localhost:11434/v1', model: 'qwen2.5:14b' },
  custom: { label: '其他 OpenAI 兼容服务', base_url: '', model: '' },
};

export class LLMError extends UpstreamError {
  constructor(message) { super(message); this.name = 'LLMError'; }
}

export class LLMBudgetExceeded extends LLMError {
  constructor(message) { super(message); this.name = 'LLMBudgetExceeded'; }
  get status() { return 402; }
  get code() { return 'budget_exceeded'; }
}

async function checkBudget(cfg) {
  const message = await SpendGuard.refusal(cfg, 'llm');
  if (message) throw new LLMBudgetExceeded(message);
}

export const MAX_ATTEMPTS = 3;
const RETRYABLE_STATUS = new Set([408, 409, 425, 429, 500, 502, 503, 504]);
const monotonic = () => (globalThis.performance?.now?.() ?? Date.now());
const elapsedMs = started => Math.max(0, Math.trunc(monotonic() - started));
export const timing = { sleep: ms => new Promise(resolve => setTimeout(resolve, ms)) };

/** Whether a failed request is safe to send again. */
export function retryable(err) {
  const textValue = String(err?.message ?? err ?? '');
  const match = /返回\s*(\d{3})/.exec(textValue);
  if (match) return RETRYABLE_STATUS.has(Number(match[1]));
  const lowered = textValue.toLowerCase();
  return ['连不上', '超时', 'timeout', 'timed out', 'connection', 'network',
    'temporarily unavailable', 'temporary failure'].some(marker => lowered.includes(marker));
}

/** Exponential backoff with bounded jitter, in milliseconds. */
export function backoff(attempt) {
  const base = 0.8;
  return Math.min(8.0, base * 2 ** Math.max(0, attempt - 1) + Math.random() * base * 0.4) * 1000;
}

const zeroUsage = () => ({ prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 });

/** Usage recorder installed by services/usage.js: (event, meta) => Promise|void. */
export const usageRecorder = { record: null };

/** Rough token count used only when a provider omits its usage object. */
export function estimateTokens(textValue) {
  textValue = textValue || '';
  let cjk = 0;
  let punct = 0;
  for (const ch of textValue) {
    if (ch.codePointAt(0) > 0x2E80) cjk += 1;
    if ('.,!?;:()[]{}"“”‘’—-'.includes(ch)) punct += 1;
  }
  const words = (textValue.match(/[A-Za-z0-9']+/g) || []).length;
  return Math.max(1, cjk + Math.trunc(words * 1.3) + Math.floor(punct / 2));
}

function intOrZero(value) {
  try { return value ? int(value) : 0; } catch { return 0; }
}

export function tokensFrom(usage) {
  usage = isDict(usage) ? usage : {};
  const prompt = intOrZero(usage.prompt_tokens ?? usage.input_tokens);
  const completion = intOrZero(usage.completion_tokens ?? usage.output_tokens);
  const total = intOrZero(usage.total_tokens);
  const details = isDict(usage.prompt_tokens_details) ? usage.prompt_tokens_details : {};
  const cached = intOrZero(usage.prompt_cache_hit_tokens ?? details.cached_tokens);
  return [prompt, completion, total || prompt + completion, cached];
}

async function report(cfg, task, model, meta, {
  usage = null, promptText = '', completionText = '', estimated = false, latencyMs = 0, status = 'ok', attempts = 1,
} = {}) {
  if (!usageRecorder.record) return;
  let prompt; let completion; let total; let cached;
  if (usage && Object.keys(usage).length) {
    [prompt, completion, total, cached] = tokensFrom(usage);
  } else {
    prompt = estimateTokens(promptText);
    completion = estimateTokens(completionText);
    total = prompt + completion;
    cached = 0;
    estimated = true;
  }
  try {
    await usageRecorder.record({
      provider: cfg.provider || '', model: model || '', task: task || '',
      prompt_tokens: prompt, completion_tokens: completion, total_tokens: total,
      cached_tokens: cached, estimated: Boolean(estimated),
      latency_ms: Math.max(0, Math.trunc(latencyMs || 0)),
      status: String(status || 'ok').slice(0, 20), attempts: Math.max(1, Math.trunc(attempts || 1)),
    }, meta || {});
  } catch {
    // Usage bookkeeping must never break an otherwise successful model call.
  }
}

const promptText = messages => (messages || []).filter(isDict).map(m => String(m.content ?? '')).join('\n');

export function endpoint(baseUrl) {
  const base = String(baseUrl || '').trim().replace(/\/+$/, '');
  if (!base) throw new LLMError('还没有填写 API 地址。请在“设置”里选择服务商。');
  return base.endsWith('/chat/completions') ? base : base + '/chat/completions';
}

export function requestBody(cfg, messages, jsonMode, stream, temperature, model) {
  const body = { model: model || cfg.model || '', messages, temperature, stream };
  if (jsonMode && (cfg.json_mode ?? true)) body.response_format = { type: 'json_object' };
  const extra = String(cfg.extra || '').trim();
  if (extra) {
    let parsed;
    try { parsed = JSON.parse(extra); } catch { throw new LLMError('“额外请求参数”不是有效的 JSON。'); }
    Object.assign(body, parsed);
  }
  return body;
}

const HINTS = {
  401: 'API key 无效或已过期。', 402: '账户余额不足。', 403: '没有权限调用这个模型。',
  404: '地址或模型名不对。', 429: '请求太频繁或额度用尽，稍后再试。',
};

function requestHeaders(cfg, stream) {
  const headers = { 'Content-Type': 'application/json', Accept: stream ? 'text/event-stream' : 'application/json' };
  const key = String(cfg.api_key || '').trim();
  if (key) headers.Authorization = 'Bearer ' + key;
  if (String(cfg.base_url || '').includes('openrouter.ai')) headers['X-Title'] = 'Parley';
  return headers;
}

const httpError = (status, detail) => new LLMError(`模型服务返回 ${status}。${HINTS[status] ?? ''} ${slice(detail, 0, 400)}`.trim());
const networkError = err => {
  if (err?.name === 'AbortError') return new LLMError('模型服务响应超时。');
  const out = new LLMError(`连不上模型服务：${err?.message || err}。请检查网络或 API 地址。`);
  out.network = true;
  return out;
};

/** POST a streaming body; resolves to a fetch Response with a 2xx status, or throws LLMError. */
async function request(cfg, body, timeout) {
  const url = endpoint(cfg.base_url);
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout * 1000);
  let res;
  try {
    res = await rt.http.fetch(url, { method: 'POST', headers: requestHeaders(cfg, body.stream), body: JSON.stringify(body), signal: ctl.signal });
  } catch (err) {
    clearTimeout(timer);
    throw networkError(err);
  }
  if (!res.ok) {
    clearTimeout(timer);
    throw httpError(res.status, await res.text().catch(() => ''));
  }
  res.stopTimer = () => clearTimeout(timer);
  return res;
}

/** POST a non-streaming body through rt.http.request (native on the phone: no CORS); resolves to the text. */
async function requestText(cfg, body, timeout) {
  const url = endpoint(cfg.base_url);
  let res;
  try {
    res = await rt.http.request(url, { method: 'POST', headers: requestHeaders(cfg, false), body: JSON.stringify(body), timeout: timeout * 1000 });
  } catch (err) {
    throw networkError(err);
  }
  const text = new TextDecoder().decode(res.body);
  if (res.status >= 400) throw httpError(res.status, text);
  return text;
}

/** Full text of one completion. */
export async function complete(cfg, messages, {
  jsonMode = false, temperature = 0.7, task = '', model = null, timeout = 120, usage = null,
} = {}) {
  const started = monotonic();
  if ((cfg.provider ?? 'demo') === 'demo') {
    const textValue = demoRespond(task, messages);
    await report(cfg, task, model || cfg.model || 'demo', usage, {
      promptText: promptText(messages), completionText: textValue, latencyMs: elapsedMs(started),
    });
    return textValue;
  }
  await checkBudget(cfg);
  const body = requestBody(cfg, messages, jsonMode, false, temperature, model);
  let attempts = 0;
  let last = null;
  let payload = null;
  const fail = async (extra = {}) => report(cfg, task, body.model, usage, {
    usage: zeroUsage(), status: 'error', attempts, latencyMs: elapsedMs(started), ...extra,
  });
  while (attempts < MAX_ATTEMPTS) {
    attempts += 1;
    try {
      const raw = await requestText(cfg, body, timeout);
      try {
        payload = JSON.parse(raw);
      } catch {
        await fail();
        throw Object.assign(new LLMError('模型服务返回的不是 JSON。'), { final: true });
      }
      break;
    } catch (err) {
      if (err.final || !(err instanceof LLMError)) throw err;
      last = err;
      const message = err.message;
      // Some providers reject response_format; retry once without it.
      if (jsonMode && 'response_format' in body && attempts < MAX_ATTEMPTS
        && (message.includes('400') || message.includes('422'))) {
        delete body.response_format;
        await timing.sleep(backoff(attempts));
        continue;
      }
      if (attempts < MAX_ATTEMPTS && retryable(err)) {
        await timing.sleep(backoff(attempts));
        continue;
      }
      await fail();
      throw err;
    }
  }
  if (payload === null) {
    await fail();
    throw last || new LLMError('模型服务暂时不可用。');
  }
  let textValue;
  try {
    textValue = payload.choices[0].message.content || '';
  } catch {
    await fail({ usage: payload?.usage || zeroUsage() });
    throw new LLMError('模型服务返回格式无法识别：' + slice(JSON.stringify(payload), 0, 300));
  }
  await report(cfg, task, body.model, usage, {
    usage: payload.usage, promptText: promptText(messages), completionText: textValue,
    attempts, latencyMs: elapsedMs(started),
  });
  return textValue;
}

async function* lines(body) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index;
      while ((index = buffer.indexOf('\n')) >= 0) {
        yield buffer.slice(0, index);
        buffer = buffer.slice(index + 1);
      }
    }
    buffer += decoder.decode();
    if (buffer) yield buffer;
  } finally {
    reader.cancel().catch(() => {});
  }
}

/** Text deltas of one streamed completion (async generator). */
export async function* stream(cfg, messages, {
  temperature = 0.8, task = '', model = null, timeout = 120, usage = null,
} = {}) {
  const started = monotonic();
  if ((cfg.provider ?? 'demo') === 'demo') {
    const textValue = demoRespond(task, messages);
    for (const piece of textValue.match(/\S+\s*/g) || []) yield piece;
    await report(cfg, task, model || cfg.model || 'demo', usage, {
      promptText: promptText(messages), completionText: textValue, latencyMs: elapsedMs(started),
    });
    return;
  }
  await checkBudget(cfg);
  const body = requestBody(cfg, messages, false, true, temperature, model);
  const streamOptions = isDict(body.stream_options) ? body.stream_options : {};
  if (!('include_usage' in streamOptions)) streamOptions.include_usage = true;
  body.stream_options = streamOptions;
  let attempts = 0;
  let res = null;
  while (attempts < MAX_ATTEMPTS) {
    attempts += 1;
    try {
      res = await request(cfg, body, timeout);
      break;
    } catch (err) {
      if (!(err instanceof LLMError)) throw err;
      if (err.network && rt.http.native) {
        // The phone's web view could not stream from this provider (often CORS):
        // ask once through the native layer and hand over the whole reply.
        delete body.stream_options;
        body.stream = false;
        const raw = await requestText(cfg, body, timeout);
        const payload = JSON.parse(raw);
        const textValue = payload?.choices?.[0]?.message?.content || '';
        await report(cfg, task, body.model, usage, {
          usage: payload.usage, promptText: promptText(messages), completionText: textValue, attempts, latencyMs: elapsedMs(started),
        });
        if (textValue) yield textValue;
        return;
      }
      const message = err.message;
      if ((message.includes('stream_options') || message.includes('include_usage')) && attempts < MAX_ATTEMPTS) {
        delete body.stream_options;
        await timing.sleep(backoff(attempts));
        continue;
      }
      if (attempts < MAX_ATTEMPTS && retryable(err)) {
        await timing.sleep(backoff(attempts));
        continue;
      }
      await report(cfg, task, body.model, usage, {
        usage: zeroUsage(), status: 'error', attempts, latencyMs: elapsedMs(started),
      });
      throw err;
    }
  }
  let status = 'ok';
  let usageObj = null;
  const parts = [];
  try {
    const ctype = res.headers.get('Content-Type') || '';
    if (!ctype.includes('event-stream') && ctype.includes('json')) {
      // Provider ignored stream=true.
      const payload = JSON.parse(await res.text());
      const textValue = payload.choices[0].message.content || '';
      parts.push(textValue);
      usageObj = payload.usage;
      yield textValue;
      return;
    }
    for await (const raw of lines(res.body)) {
      const line = raw.trim();
      if (!line.startsWith('data:')) continue;
      const data = line.slice(5).trim();
      if (data === '[DONE]') break;
      let chunk;
      try { chunk = JSON.parse(data); } catch { continue; }
      if (chunk.usage) usageObj = chunk.usage;
      const choices = chunk.choices || [];
      if (!choices.length) continue;
      const delta = choices[0].delta || {};
      if (delta.content) {
        parts.push(delta.content);
        yield delta.content;
      }
    }
  } catch (err) {
    status = 'error';
    throw err;
  } finally {
    res.stopTimer?.();
    // Also runs when the caller stops early (the learner left the page): the tokens were still billed.
    const failedBeforeOutput = status === 'error' && !parts.length && !usageObj;
    await report(cfg, task, body.model, usage, {
      usage: failedBeforeOutput ? zeroUsage() : usageObj,
      promptText: promptText(messages), completionText: parts.join(''),
      status, attempts, latencyMs: elapsedMs(started),
    });
  }
}

/** A parsed JSON object, retrying once if the model's output is not valid JSON. */
export async function completeJson(cfg, messages, {
  temperature = 0.6, task = '', model = null, timeout = 180, usage = null,
} = {}) {
  let textValue = await complete(cfg, messages, { jsonMode: true, temperature, task, model, timeout, usage });
  try {
    return extractJson(textValue);
  } catch {
    const retry = [...messages,
      { role: 'assistant', content: slice(textValue, 0, 4000) },
      { role: 'user', content: 'That was not valid JSON. Reply again with only the JSON object, no prose, no code fences.' }];
    textValue = await complete(cfg, retry, { jsonMode: true, temperature: 0.2, task, model, timeout, usage });
    try {
      return extractJson(textValue);
    } catch {
      throw new LLMError('模型没有按要求返回 JSON，请重试或换一个模型。');
    }
  }
}

export function extractJson(textValue) {
  let t = String(textValue || '').trim();
  t = t.replace(/^<think>[\s\S]*?<\/think>/, '').trim();
  const fence = /```(?:json)?\s*([\s\S]*?)```/.exec(t);
  if (fence) t = fence[1].trim();
  let value;
  try {
    value = JSON.parse(t);
  } catch {
    const start = t.indexOf('{');
    const end = t.lastIndexOf('}');
    if (start < 0 || end <= start) throw new Error('no json');
    value = JSON.parse(t.slice(start, end + 1));
  }
  if (!isDict(value)) throw new Error('not an object');
  return value;
}
