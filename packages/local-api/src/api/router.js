/**
 * The /api routes of the desktop server (apps/api/src/parley/api/routes), served
 * in-process: handle(Request) -> Response. Same paths, bodies, status codes and
 * error shapes, so the web front end runs unchanged on top of it.
 */
import { LOCAL_USER } from '../core/config.js';
import { ApiError, UpstreamError } from '../core/errors.js';
import { int, isDict, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';
import * as backup from '../services/backup.js';
import * as catalog from '../services/catalog.js';
import * as conversations from '../services/conversations.js';
import * as grammar from '../services/grammar.js';
import * as plan from '../services/plan.js';
import * as review from '../services/review/index.js';
import * as scenarios from '../services/scenarios.js';
import * as series from '../services/series.js';
import * as settings from '../services/settings.js';
import * as speech from '../services/speech.js';
import { conversationSpeech } from '../services/stats/index.js';
import * as themes from '../services/themes.js';
import * as ttsService from '../services/ttsService.js';
import * as usage from '../services/usage.js';

export const VERSION = '1.0.0-mobile';
const MAX_BODY = 200_000;
const BIG_BODIES = [/^\/api\/backup\/restore$/, /^\/api\/messages\/\d+\/speech$/, /^\/api\/asr$/];

/** Pydantic-style request validation error; loc is like ['body', 'id']. */
class ValidationError extends Error {
  constructor(loc, msg, type = 'int_parsing') {
    const where = loc.filter(part => !['body', 'query', 'path'].includes(part)).join('.');
    super(where ? `${where}: ${msg}` : msg);
    this.loc = loc;
    this.msg = msg;
    this.type = type;
  }
}
const B = name => ['body', name];
const Q = name => ['query', name];

const json = (data, status = 200, headers = {}) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json; charset=utf-8', ...headers },
});

/** Pydantic's lax int: ints, integral floats and integer strings. */
function asInt(value, loc) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'boolean') return value ? 1 : 0;
  if (typeof value === 'number' && Number.isInteger(value)) return value;
  if (typeof value === 'string' && /^\s*[+-]?\d+\s*$/.test(value)) return parseInt(value, 10);
  throw new ValidationError(loc, 'Input should be a valid integer, unable to parse string as an integer');
}

function asStr(value, loc) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') return value;
  throw new ValidationError(loc, 'Input should be a valid string', 'string_type');
}

function asBool(value, loc, fallback = null) {
  if (value === null || value === undefined) return fallback;
  if (typeof value === 'boolean') return value;
  if (value === 0 || value === 1) return Boolean(value);
  if (typeof value === 'string') {
    const v = value.trim().toLowerCase();
    if (['true', '1', 'yes', 'on', 't', 'y'].includes(v)) return true;
    if (['false', '0', 'no', 'off', 'f', 'n'].includes(v)) return false;
  }
  throw new ValidationError(loc, 'Input should be a valid boolean', 'bool_parsing');
}

const pick = (body, keys) => Object.fromEntries(keys.filter(k => k in body).map(k => [k, body[k]]));
const cfg = () => settings.loadConfig();
const pathInt = (value, name) => asInt(value, ['path', name]);

const routes = [];
const route = (method, pattern, handler, opts = {}) => {
  const keys = [];
  const re = new RegExp('^' + pattern.replace(/\{(\w+)\}/g, (_, k) => { keys.push(k); return '([^/]+)'; }) + '$');
  routes.push({ method, re, keys, handler, ...opts });
};

// auth: the phone has one local account
route('GET', '/api/auth/me', () => ({ user: LOCAL_USER, has_users: true }));
route('POST', '/api/auth/register', () => ({ user: LOCAL_USER }));
route('POST', '/api/auth/login', () => ({ user: LOCAL_USER }));
route('POST', '/api/auth/logout', () => ({ ok: true }));

// system
route('GET', '/api/health', () => ({ ok: true, version: VERSION }));
route('GET', '/api/backup', async () => new Response(await backup.createBackup(), {
  headers: { 'Content-Type': 'application/x-sqlite3', 'Content-Disposition': `attachment; filename="${backup.backupFilename()}"` },
}));
route('POST', '/api/backup/restore', async ({ raw }) => backup.restoreBackup(raw), { rawBody: true });

// settings
route('GET', '/api/settings', async () => settings.publicConfig(await cfg()));
route('POST', '/api/settings', ({ body }) => settings.updateConfig(body));
route('POST', '/api/settings/test', async () => settings.testConnection(await cfg()));
route('POST', '/api/theme/generate', async ({ body }) => themes.generate(await cfg(), asStr(body.prompt, B('prompt')) || ''));

// today and jobs
route('GET', '/api/jobs/active', async () => ({ job: await scenarios.findActiveGenerationJob() }));
route('GET', '/api/jobs/{job_id}', async ({ params }) => {
  const job = await scenarios.findGenerationJob(params.job_id);
  if (!job) throw new ApiError('生成任务不存在', 404);
  return job;
});
route('GET', '/api/today', async () => catalog.todayPage(rt.db, await cfg()));
route('GET', '/api/today/plan', ({ query }) => plan.buildPlan(asInt(query.get('minutes') ?? 20, Q('minutes'))));
route('POST', '/api/today/generate', async ({ body }) => {
  const ids = await scenarios.generateScenarios(await cfg(), { replace: Boolean(asBool(body.replace, B('replace'), false)) });
  return { created: ids.length };
});
route('POST', '/api/today/generate/async', async ({ body }) => scenarios.startGenerationJob(await cfg(), Boolean(asBool(body.replace, B('replace'), false))));
route('POST', '/api/scenarios/custom', async ({ body }) => {
  const description = (asStr(body.description, B('description')) || '').trim();
  if (!description) throw new ApiError('description 不能为空');
  const ids = await scenarios.generateScenarios(await cfg(), { custom: slice(description, 0, 1000) });
  return { scenario_id: ids[0] };
});

// conversations
route('GET', '/api/conversations/{id}', async ({ params }) => {
  const cid = pathInt(params.id, 'conversation_id');
  return rt.db.tx(async db => {
    const conv = await catalog.getConversation(db, cid);
    conv.speech = await conversationSpeech(db, cid);
    return conv;
  });
});
route('POST', '/api/conversations', ({ body }) => rt.db.tx(db => catalog.startConversation(db, body.scenario_id ?? null, body.difficulty ?? null)));
route('POST', '/api/conversations/{id}/hint', async ({ params, body }) => conversations.hint(await cfg(), pathInt(params.id, 'conversation_id'), slice(asStr(body.draft, B('draft')) || '', 0, 600)));
route('POST', '/api/conversations/{id}/finish', async ({ params }) => conversations.requestFinish(await cfg(), pathInt(params.id, 'conversation_id')));
route('POST', '/api/conversations/{id}/retry', async ({ params, body }) => conversations.retry(await cfg(), pathInt(params.id, 'conversation_id'), body.difficulty ?? null));
route('POST', '/api/messages/{id}/check', async ({ params }) => conversations.checkMessage(await cfg(), pathInt(params.id, 'message_id')));
route('POST', '/api/messages/{id}/speech', ({ params, body }) => {
  const data = {};
  for (const [k, fn] of [['audio_base64', asStr], ['mime', asStr], ['duration_ms', asInt], ['transcript', asStr], ['pauses', asInt]]) {
    const v = fn(body[k], B(k));
    if (v !== null) data[k] = v;
  }
  if (!('mime' in body)) data.mime = 'audio/webm';
  return speech.saveSpeech(pathInt(params.id, 'message_id'), data);
}, { maxBody: 12_000_000 });
route('POST', '/api/asr', ({ body, request }) => speech.transcribe(body, { signal: request?.signal }), { maxBody: 12_000_000 });
route('GET', '/api/recordings', () => speech.recordingsSummary());
route('POST', '/api/recordings/clear', () => speech.clearRecordings());
route('POST', '/api/speech/{id}/delete', ({ params }) => speech.deleteRecording(pathInt(params.id, 'speech_id')));
route('GET', '/api/speech/{id}/audio', async ({ params }) => {
  const { path, mime } = await speech.audioFile(pathInt(params.id, 'speech_id'));
  return new Response(await rt.files.read(path), { headers: { 'Content-Type': mime, 'Cache-Control': 'private, max-age=86400' } });
});
route('POST', '/api/messages/{id}/translate', async ({ params }) => conversations.translateMessage(await cfg(), pathInt(params.id, 'message_id')));
route('POST', '/api/lookup', async ({ body }) => conversations.lookup(await cfg(), asStr(body.text, B('text')) || '', asStr(body.context, B('context')) || ''));
route('POST', '/api/conversations/{id}/say', async ({ params, body, request }) => {
  const cid = pathInt(params.id, 'conversation_id');
  let text = body.text ?? '';
  if (typeof text !== 'string') throw new ApiError('text 必须是文本');
  text = text.trim();
  if (!text) throw new ApiError('text 不能为空');
  const stream = await conversations.prepareStream(cid, slice(text, 0, 1500));
  const encoder = new TextEncoder();
  let ended = false;
  const finish = async () => { if (!ended) { ended = true; await stream.close(); } };
  const bodyStream = new ReadableStream({
    start(controller) {
      // The page stopped listening (left the scene): forget the half-finished turn.
      request?.signal?.addEventListener?.('abort', () => {
        finish().finally(() => { try { controller.error(new DOMException('The request was aborted.', 'AbortError')); } catch { /* closed */ } });
      });
    },
    async pull(controller) {
      try {
        const { value, done } = await stream.next();
        if (done) {
          await finish();
          controller.close();
          return;
        }
        controller.enqueue(encoder.encode('data: ' + JSON.stringify(value) + '\n\n'));
      } catch (err) {
        await finish();
        controller.error(err);
      }
    },
    async cancel() { await finish(); },
  });
  return new Response(bodyStream, { headers: { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-store' } });
});

// review and notebook
route('GET', '/api/review', async ({ query }) => catalog.reviewPage(rt.db, query.get('type') || 'all', await cfg()));
route('GET', '/api/review/calibration', async () => review.calibration(rt.db, review.targetRetention(await cfg())));
route('GET', '/api/items', ({ query }) => catalog.itemsPage(rt.db, {
  limit: asInt(query.get('limit') ?? 50, Q('limit')), offset: asInt(query.get('offset') ?? 0, Q('offset')),
  q: query.get('q') || '', kind: query.get('kind') || '', entryType: query.get('entry_type') || '',
}));
route('POST', '/api/items', ({ body }) => {
  const data = pick(body, ['entry_type', 'kind', 'conversation_id', 'data', 'saved']);
  if ('conversation_id' in data) data.conversation_id = asInt(data.conversation_id, B('conversation_id'));
  if ('saved' in data) data.saved = asBool(data.saved, B('saved'));
  if ('data' in data && data.data !== null && !isDict(data.data)) throw new ValidationError(B('data'), 'Input should be a valid dictionary', 'dict_type');
  return rt.db.tx(db => review.createItem(db, data));
});
route('POST', '/api/review/check', ({ body }) => review.check({
  id: asInt(body.id, B('id')), mode: asStr(body.mode, B('mode')), answer: asStr(body.answer, B('answer')),
}));
route('POST', '/api/review/rate', async ({ body }) => {
  const res = asStr(body.result, B('result'));
  if (!review.RATINGS.includes(res)) throw new ApiError('result 必须是 again / hard / good / easy');
  const target = review.targetRetention(await cfg());
  return rt.db.tx(db => review.rateItem(db, asInt(body.id, B('id')), res, target));
});
route('POST', '/api/items/dedupe', () => rt.db.tx(db => review.dedupeItems(db)));
route('POST', '/api/items/{id}/enrich', async ({ params }) => {
  const id = pathInt(params.id, 'item_id');
  return review.enrichItem(rt.db, id, await cfg(), {});
});
route('POST', '/api/items/{id}/dispute', ({ params, body }) => {
  const reason = isDict(body) ? body.reason : '';
  return rt.db.tx(db => review.disputeItem(db, pathInt(params.id, 'item_id'), typeof reason === 'string' ? reason : ''));
});
route('POST', '/api/items/{id}', ({ params, body }) => {
  const data = pick(body, ['saved', 'deleted']);
  for (const k of Object.keys(data)) data[k] = asBool(data[k], B(k));
  return rt.db.tx(db => review.updateItem(db, pathInt(params.id, 'item_id'), data));
});

// grammar
route('GET', '/api/grammar', () => catalog.grammarOverview(rt.db));
route('GET', '/api/grammar/sessions/{id}', ({ params }) => grammar.grammarSession(rt.db, pathInt(params.id, 'session_id')));
route('GET', '/api/grammar/{topic}', ({ params }) => catalog.topicDetail(rt.db, decodeURIComponent(params.topic)));
route('POST', '/api/grammar/drill', async ({ body }) => grammar.drill(await cfg(), asStr(body.topic, B('topic'))));
route('POST', '/api/grammar/{topic}/lesson', async ({ params, body }) => grammar.lesson(await cfg(), decodeURIComponent(params.topic), Boolean(asBool(body.regenerate, B('regenerate'), false))));
route('POST', '/api/grammar/sessions/{id}/check', async ({ params, body }) => grammar.check(
  await cfg(), pathInt(params.id, 'session_id'), body.index ?? null, asStr(body.answer, B('answer')) || '', Boolean(asBool(body.skip, B('skip'), false)),
));
route('POST', '/api/grammar/sessions/{id}/finish', ({ params }) => grammar.finish(pathInt(params.id, 'session_id')));

// series and challenges
route('GET', '/api/series', () => catalog.seriesIndex(rt.db));
route('GET', '/api/series/{id}', ({ params }) => series.seriesRow(rt.db, pathInt(params.id, 'series_id')));
route('POST', '/api/series', async ({ body }) => series.create(await cfg(), asStr(body.premise_key, B('premise_key')), body.premise ?? null));
route('POST', '/api/series/{id}/next', async ({ params }) => series.nextEpisode(await cfg(), pathInt(params.id, 'series_id')));
route('GET', '/api/challenges', () => catalog.challengesPage(rt.db));
route('POST', '/api/challenges/{key}/start', async ({ params }) => series.startChallenge(await cfg(), decodeURIComponent(params.key)));

// history, progress, usage
route('GET', '/api/history', () => catalog.historyPage(rt.db));
route('GET', '/api/stats', () => catalog.statsPage(rt.db));
route('GET', '/api/calendar', ({ query }) => catalog.calendarPage(rt.db, query.get('month')));
route('GET', '/api/usage/summary', async ({ query }) => {
  let count;
  try { count = int(query.get('days') ?? '30'); } catch { count = 30; }
  count = count <= 0 ? 0 : Math.min(count, 365);
  return usage.usageSummary(rt.db, count, await cfg());
});

// speech synthesis
route('POST', '/api/tts/voices', () => ttsService.listVoices());
const speak = preview => async ({ body }) => {
  const data = pick(body, ['text', 'conversation_id', 'gender']);
  const out = await ttsService.synthesize(data, preview);
  return new Response(await rt.files.read(out.path), { headers: { 'Content-Type': out.mime, 'Cache-Control': 'private, max-age=86400' } });
};
route('POST', '/api/tts', speak(false));
route('POST', '/api/tts/preview', speak(true));

function errorResponse(err) {
  if (err instanceof ValidationError) {
    return json({ error: err.message, detail: [{ loc: err.loc, msg: err.msg, type: err.type }] }, 422);
  }
  if (err instanceof ApiError) return json({ error: err.message }, err.status || 400);
  if (err instanceof UpstreamError) return json({ error: err.message, code: err.code }, err.status);
  rt.log?.error?.('unhandled', err);
  return json({ error: '服务内部错误：' + (err?.message || String(err)) }, 500);
}

/** Answer one request to /api/... */
export async function handle(request) {
  const url = new URL(request.url, 'http://local');
  const method = request.method.toUpperCase();
  let matched = null;
  let allowed = false;
  for (const r of routes) {
    const m = r.re.exec(url.pathname);
    if (!m) continue;
    allowed = true;
    if (r.method !== method) continue;
    matched = { r, params: Object.fromEntries(r.keys.map((k, i) => [k, decodeURIComponent(m[i + 1])])) };
    break;
  }
  if (!matched) return json({ error: allowed ? 'Method Not Allowed' : 'not found' }, allowed ? 405 : 404);
  const { r, params } = matched;
  try {
    let body = {};
    let raw = null;
    if (method !== 'GET' && method !== 'HEAD') {
      const bytes = new Uint8Array(await request.arrayBuffer());
      const limit = r.rawBody ? backup.MAX_BACKUP_BYTES : (r.maxBody || MAX_BODY);
      if (bytes.length > limit) {
        return json({ error: r.rawBody ? '备份文件超过 100 MB，拒绝恢复。' : '请求太大' }, r.rawBody ? 400 : 413);
      }
      if (r.rawBody) raw = bytes;
      else if (bytes.length) {
        try { body = JSON.parse(new TextDecoder().decode(bytes)); } catch {
          return json({ error: '请求不是有效的 JSON', detail: [{ loc: ['body'], msg: 'JSON decode error', type: 'json_invalid' }] }, 400);
        }
        if (body === null) body = {};
        if (!isDict(body)) body = {};
      }
    }
    const out = await r.handler({ params, query: url.searchParams, body, raw, request });
    return out instanceof Response ? out : json(out);
  } catch (err) {
    if (request.signal?.aborted) return json({ error: '请求已取消' }, 499);
    return errorResponse(err);
  }
}

export { BIG_BODIES };
