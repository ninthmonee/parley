/** Conversation streaming, debriefs and message helpers (mirror of services/conversations.py). */
import * as prompts from '../content/prompts.js';
import { ApiError } from '../core/errors.js';
import { isDict, slice, str, truthy } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { addDays, now, today } from '../core/time.js';
import * as llm from '../providers/llm.js';
import * as tts from '../providers/tts.js';
import { getConversation, history, newConversation } from './catalog.js';
import { prepareHistory } from './contextBudget.js';
import { loadConfig, tagsActive } from './settings.js';

export const END_MARK = '[[END]]';
const FINISHING = new Set();
const cut = (value, n) => slice(str(value ?? ''), 0, n);
const dumps = v => JSON.stringify(v);

export const isFinishing = cid => FINISHING.has(cid);

async function finishing(cid, fn) {
  if (FINISHING.has(cid)) throw new ApiError('这场对话正在复盘，请稍候。', 409);
  FINISHING.add(cid);
  try { return await fn(); } finally { FINISHING.delete(cid); }
}

export async function finishConversation(cfg, cid) {
  const conv = await getConversation(rt.db, cid);
  if (conv.status === 'done' && truthy(conv.debrief)) return conv;
  const sc = conv.scenario;
  const msgs = conv.messages;
  let previous = null;
  const prev = await rt.db.get(
    `SELECT c.id FROM conversations c JOIN debriefs d ON d.conversation_id=c.id
     WHERE c.scenario_id=? AND c.id<? ORDER BY c.id DESC LIMIT 1`, [sc.id, cid],
  );
  if (prev) previous = await getConversation(rt.db, prev.id);
  if (previous) {
    const [prevRecent, prevSummary] = await prepareHistory(cfg, previous.id, previous, previous.messages, 'debrief');
    previous = { ...previous, messages: prevRecent, context_summary: prevSummary };
  }
  const [recent, summary] = await prepareHistory(cfg, cid, conv, msgs, 'debrief');
  const disputed = await recentDisputes(rt.db);
  const raw = await llm.completeJson(cfg, prompts.debriefMessages(sc, cfg.level, recent, previous, summary, disputed), {
    temperature: 0.3, task: 'debrief', model: cfg.analysis_model || null, timeout: 240, usage: { conversationId: cid },
  });
  const data = prompts.cleanDebrief(raw, msgs);
  reconcileWithLive(data, msgs);
  if (previous) {
    data.previous = { conversation_id: previous.id, scores: previous.debrief.scores, difficulty: previous.difficulty ?? null };
  } else {
    delete data.progress;
  }
  return rt.db.tx(async db => {
    await saveDebrief(db, cid, data);
    return getConversation(db, cid);
  });
}

const norm = t => str(t ?? '').toLowerCase().replaceAll('’', "'").replace(/[^a-z0-9' ]+/g, ' ').split(/\s+/).filter(Boolean);

export function contains(line, clause) {
  const a = norm(line);
  const b = norm(clause);
  if (!b.length) return false;
  for (let i = 0; i < a.length - b.length + 1; i += 1) {
    if (b.every((w, k) => a[i + k] === w)) return true;
  }
  return false;
}

export function reconcileWithLive(data, messages) {
  const lines = messages.filter(m => m.role === 'user');
  const locate = clause => {
    for (let i = 0; i < lines.length; i += 1) if (contains(lines[i].content, clause)) return [i + 1, lines[i]];
    return [null, null];
  };
  const covered = new Set();
  for (const item of data.corrections) {
    const [number, message] = locate(item.original);
    if (!message) { item.source = 'debrief'; continue; }
    item.turn = number;
    const feedback = isDict(message.feedback) ? message.feedback : null;
    if (feedback === null) item.source = 'debrief';
    else if (truthy(feedback.ok)) { item.source = 'debrief'; item.revises_live = true; }
    else { item.source = 'both'; covered.add(message.id); }
  }
  for (const collection of [data.upgrades, data.tone]) {
    for (const item of collection) {
      const [number] = locate(item.original || '');
      if (number) item.turn = number;
    }
  }
  lines.forEach((message, index) => {
    const feedback = isDict(message.feedback) ? message.feedback : null;
    if (!feedback || truthy(feedback.ok) || covered.has(message.id)) return;
    const corrected = str(feedback.corrected || '').trim();
    if (!corrected || dumps(norm(corrected)) === dumps(norm(message.content))) return;
    data.corrections.push({
      turn: index + 1, original: slice(message.content, 0, 600), corrected: slice(corrected, 0, 600),
      type: 'other', explanation_zh: cut(feedback.note_zh || '对话中即时纠错指出的问题。', 600),
      practice: { prompt_zh: '', answer: '', answers: [], situation_zh: '' }, source: 'live',
    });
  });
  data.corrections = data.corrections
    .map((item, i) => [item, i])
    .sort((x, y) => ((x[0].turn || 0) - (y[0].turn || 0)) || x[1] - y[1])
    .map(([item]) => item)
    .slice(0, 12);
  return data;
}

export async function recentDisputes(db, limit = 8) {
  const out = [];
  for (const row of await db.all(
    `SELECT data FROM items WHERE kind='mistake' AND json_extract(data, '$.disputed') IS NOT NULL
     ORDER BY id DESC LIMIT ?`, [limit],
  )) {
    const data = JSON.parse(row.data);
    if (truthy(data.original) && truthy(data.corrected)) out.push({ original: data.original, corrected: data.corrected });
  }
  return out;
}

export async function saveDebrief(db, cid, data) {
  await db.run('INSERT OR REPLACE INTO debriefs(conversation_id, data, created_at) VALUES (?,?,?)', [cid, dumps(data), now()]);
  await db.run(
    `DELETE FROM items WHERE conversation_id=? AND COALESCE(origin, 'debrief')='debrief'
     AND saved=0 AND id NOT IN (SELECT item_id FROM reviews)`, [cid],
  );
  const existing = new Set();
  for (const row of await db.all('SELECT kind, data FROM items WHERE conversation_id=? AND deleted=0', [cid])) {
    const entry = JSON.parse(row.data);
    const key = row.kind === 'mistake' ? entry.original : entry.en;
    if (truthy(key)) existing.add(`${row.kind}\u0000${str(key).trim().toLowerCase()}`);
  }
  const tomorrow = addDays(today(), 1);
  for (const c of data.corrections) {
    if (existing.has(`mistake\u0000${str(c.original || '').trim().toLowerCase()}`)) continue;
    await db.run(
      `INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at, origin)
       VALUES ('mistake',?,?,?,1,?,?, 'debrief')`, [cid, dumps(c), c.type, tomorrow, now()],
    );
  }
  for (const e of data.expressions) {
    if (existing.has(`expression\u0000${str(e.en || '').trim().toLowerCase()}`)) continue;
    await db.run(
      `INSERT INTO items(kind, conversation_id, data, saved, due, created_at, origin)
       VALUES ('expression',?,?,0,?,?, 'debrief')`, [cid, dumps(e), tomorrow, now()],
    );
  }
  await db.run("UPDATE conversations SET status='done', finished_at=? WHERE id=?", [now(), cid]);
}

/** Text of the partner's reply that is safe to show, without the end marker. */
export function visibleReply(raw, final = false) {
  const t = raw.replaceAll(END_MARK, '');
  if (!final) {
    for (let n = END_MARK.length - 1; n > 0; n -= 1) {
      if (t.endsWith(END_MARK.slice(0, n))) return t.slice(0, -n);
    }
  }
  return t;
}

const dropUserLine = id => rt.db.run('DELETE FROM messages WHERE id=?', [id]);

/**
 * Validate and persist the learner's line, then return the reply stream:
 * { events: AsyncIterable<event>, close() }. close() before 'done' was saved
 * forgets the learner's line, so it can simply be said again.
 */
export async function prepareStream(cid, textValue) {
  const cfg = await loadConfig();
  const [conv, userId, msgs] = await rt.db.tx(async db => {
    const c = await getConversation(db, cid);
    if (c.status !== 'active') throw new ApiError('这场对话已经结束。可以选择“再练一次”。');
    if (isFinishing(cid)) throw new ApiError('这场对话正在复盘，不能再继续说了。', 409);
    const cur = await db.run("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)", [cid, textValue, now()]);
    return [c, cur.lastId, await history(db, cid)];
  });
  let recent;
  let summary;
  try {
    [recent, summary] = await prepareHistory(cfg, cid, conv, msgs, 'roleplay');
  } catch (err) {
    await dropUserLine(userId);
    throw err;
  }
  const state = { preserved: false, closed: false };
  async function* events() {
    const parts = [];
    let sent = 0;
    yield { type: 'user', id: userId };
    try {
      const deltas = llm.stream(cfg, prompts.roleplayMessages(
        conv.scenario, cfg.level, recent, tagsActive(cfg), conv.difficulty ?? null, Boolean(conv.listening), summary,
      ), { task: 'roleplay', usage: { conversationId: cid } });
      for await (const delta of deltas) {
        parts.push(delta);
        const visible = visibleReply(parts.join(''));
        if (visible.length > sent) {
          yield { type: 'delta', delta: visible.slice(sent) };
          sent = visible.length;
        }
      }
    } catch (err) {
      if (!(err instanceof llm.LLMError)) throw err;
      await dropUserLine(userId);
      state.preserved = true; // nothing left to undo
      yield { type: 'error', message: err.message, user_id: userId, code: err.code || 'llm_failed' };
      return;
    }
    const raw = parts.join('');
    const reply = visibleReply(raw, true).trim() || '…';
    const cur = await rt.db.run("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)", [cid, reply, now()]);
    state.preserved = true;
    yield { type: 'done', id: cur.lastId, text: reply, ended: raw.includes(END_MARK) };
  }
  const iterator = events();
  return {
    userId,
    [Symbol.asyncIterator]() { return this; },
    next: () => iterator.next(),
    async close() {
      if (state.closed) return;
      state.closed = true;
      try { await iterator.return(); } catch { /* already finished */ }
      if (!state.preserved) {
        try { await dropUserLine(userId); } catch { /* best effort */ }
      }
    },
  };
}

export async function hint(cfg, cid, draft = '') {
  const conv = await getConversation(rt.db, cid);
  const [recent, summary] = await prepareHistory(cfg, cid, conv, conv.messages, 'hint', false);
  const raw = await llm.completeJson(cfg, prompts.hintMessages(conv.scenario, recent, cut(draft || '', 600), summary), {
    task: 'hint', usage: { conversationId: cid },
  });
  const options = (Array.isArray(raw.options) ? raw.options : [])
    .filter(o => isDict(o) && truthy(o.en))
    .map(o => ({ style: cut(o.style ?? '', 20), en: cut(o.en ?? '', 300), zh: cut(o.zh ?? '', 300) }))
    .slice(0, 4);
  return { tip_zh: cut(raw.tip_zh || '', 300), options };
}

export async function retry(cfg, cid, difficulty = null) {
  return rt.db.tx(async db => {
    const conv = await getConversation(db, cid);
    const diff = [1, 2, 3].includes(difficulty) ? difficulty : (conv.difficulty ?? null);
    return { id: await newConversation(db, conv.scenario, diff, Boolean(conv.listening)) };
  });
}

export async function requestFinish(cfg, cid) {
  const conv = await getConversation(rt.db, cid);
  if (conv.status === 'done' && truthy(conv.debrief)) return conv;
  if (!conv.messages.some(x => x.role === 'user')) throw new ApiError('至少说一句再结束，复盘才有内容。');
  return finishing(cid, () => finishConversation(cfg, cid));
}

export async function checkMessage(cfg, mid) {
  const row = await rt.db.get('SELECT * FROM messages WHERE id=?', [mid]);
  if (!row || row.role !== 'user') throw new ApiError('消息不存在', 404);
  const conv = await getConversation(rt.db, row.conversation_id);
  const prev = await rt.db.get(
    `SELECT content FROM messages WHERE conversation_id=? AND id<? AND role='partner' ORDER BY id DESC LIMIT 1`,
    [row.conversation_id, mid],
  );
  const disputed = await recentDisputes(rt.db);
  const raw = await llm.completeJson(cfg, prompts.checkMessages(conv.scenario, prev ? prev.content : '', row.content, disputed), {
    temperature: 0.2, task: 'check', timeout: 60, usage: { conversationId: row.conversation_id },
  });
  const fb = {
    ok: truthy(raw.ok), corrected: cut(raw.corrected || '', 600),
    natural: cut(raw.natural || '', 600), note_zh: cut(raw.note_zh || '', 300),
  };
  await rt.db.run('UPDATE messages SET feedback=? WHERE id=?', [dumps(fb), mid]);
  return fb;
}

export async function translateMessage(cfg, mid) {
  const row = await rt.db.get('SELECT * FROM messages WHERE id=?', [mid]);
  if (!row) throw new ApiError('消息不存在', 404);
  if (row.translation) return JSON.parse(row.translation);
  const conv = await getConversation(rt.db, row.conversation_id);
  const prev = await rt.db.get(
    'SELECT content FROM messages WHERE conversation_id=? AND id<? ORDER BY id DESC LIMIT 1', [row.conversation_id, mid],
  );
  const raw = await llm.completeJson(cfg, prompts.translateMessages(conv.scenario, prev ? prev.content : '', tts.stripTags(row.content)), {
    temperature: 0.2, task: 'translate', timeout: 60, usage: { conversationId: row.conversation_id },
  });
  const out = { zh: cut(raw.zh || '', 800), note_zh: cut(raw.note_zh || '', 400) };
  await rt.db.run('UPDATE messages SET translation=? WHERE id=?', [dumps(out), mid]);
  return out;
}

export function bodyText(data, key, limit = 2000, required = true) {
  const value = data[key] ?? '';
  if (typeof value !== 'string') throw new ApiError(`${key} 必须是文本`);
  const v = value.trim();
  if (required && !v) throw new ApiError(`${key} 不能为空`);
  return slice(v, 0, limit);
}

export async function lookup(cfg, textValue, context = '', usage = null) {
  textValue = bodyText({ text: textValue }, 'text', 80);
  context = cut(context || '', 600);
  const key = slice(textValue.toLowerCase() + '|' + context.toLowerCase(), 0, 700);
  const row = await rt.db.get('SELECT data FROM lookups WHERE key=?', [key]);
  if (row) return JSON.parse(row.data);
  const raw = await llm.completeJson(cfg, prompts.lookupMessages(textValue, tts.stripTags(context)), {
    temperature: 0.2, task: 'lookup', timeout: 60, usage,
  });
  const out = {};
  for (const k of ['headword', 'ipa', 'pos', 'meaning_zh', 'usage_zh', 'example', 'example_zh']) out[k] = cut(raw[k] || '', 400);
  await rt.db.run('INSERT OR REPLACE INTO lookups(key, data, created_at) VALUES (?,?,?)', [key, dumps(out), now()]);
  return out;
}
