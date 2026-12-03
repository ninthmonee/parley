/** Notebook mutations (mirror of services/review/notebook.py). */
import * as reviewPrompts from '../../content/review_prompts.js';
import { ApiError } from '../../core/errors.js';
import { compare, int, isDict, max, slice, str, truthy } from '../../core/py.js';
import { addDays, now, today } from '../../core/time.js';
import * as llm from '../../providers/llm.js';
import { itemRow } from '../catalog.js';
import { inferEntryType, primaryText } from './cards.js';
import { normalizeText, text } from './matching.js';

const dumps = value => JSON.stringify(value);

export function nonempty(value) {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') return Boolean(value.trim());
  if (Array.isArray(value)) return value.length > 0;
  if (isDict(value)) return Object.keys(value).length > 0;
  return true;
}

export function uniqueValues(values, limit = 6) {
  const out = [];
  const seen = new Set();
  for (const value of values) {
    const t = text(value);
    const key = normalizeText(t) || t.toLowerCase();
    if (t && key && !seen.has(key)) {
      seen.add(key);
      out.push(t);
      if (limit && out.length >= limit) break;
    }
  }
  return out;
}

export const practicePayload = data => (isDict(data) && isDict(data.practice) ? data.practice : {});

function pushValues(values, value) {
  if (typeof value === 'string') values.push(value);
  else if (Array.isArray(value)) values.push(...value);
}

export function practiceAnswerValues(practice) {
  const values = [];
  if (isDict(practice)) {
    for (const key of ['answers', 'accepted', 'alternatives']) pushValues(values, practice[key]);
    const v = text(practice.answer);
    if (v) values.push(v);
  }
  return uniqueValues(values, 6);
}

export function practiceComplete(data) {
  const practice = practicePayload(data);
  return Boolean(text(practice.prompt_zh) && practiceAnswerValues(practice).length && text(practice.situation_zh));
}

export function mergePractice(existing, generated) {
  const practice = isDict(existing) ? { ...existing } : {};
  generated = isDict(generated) ? generated : {};
  for (const key of ['prompt_zh', 'situation_zh']) {
    const v = text(generated[key]);
    if (v && !text(practice[key])) practice[key] = v;
  }
  const answers = uniqueValues([...practiceAnswerValues(practice), ...practiceAnswerValues(generated)], 3);
  if (answers.length) {
    practice.answers = answers;
    if (!text(practice.answer)) practice.answer = answers[0];
  }
  return practice;
}

export async function enrichItem(db, itemId, cfg = null, usage = null) {
  const row = await db.get('SELECT * FROM items WHERE id=? AND deleted=0', [itemId]);
  if (!row) throw new ApiError('条目不存在', 404);
  const item = itemRow(row);
  const data = isDict(item.data) ? item.data : {};
  if (practiceComplete(data)) return item;
  cfg = isDict(cfg) ? cfg : {};
  let raw;
  try {
    raw = await llm.completeJson(cfg, reviewPrompts.enrichMessages(item), {
      temperature: 0.4, task: 'review_enrich', model: cfg.analysis_model || null, usage,
    });
  } catch (err) {
    if (err instanceof llm.LLMError) throw new ApiError(err.message || '复习卡补齐失败，请稍后重试。', 502);
    throw err;
  }
  const generated = reviewPrompts.cleanEnrich(raw);
  if (!['prompt_zh', 'answers', 'situation_zh'].some(k => truthy(generated[k]))) {
    throw new ApiError('模型没有返回可用的复习卡内容，请重试。', 502);
  }
  const updated = { ...data, practice: mergePractice(data.practice, generated) };
  await db.run('UPDATE items SET data=? WHERE id=?', [dumps(updated), row.id]);
  return itemRow(await db.get('SELECT * FROM items WHERE id=?', [row.id]));
}

export function itemData(row) {
  try {
    const value = JSON.parse(row.data || '{}');
    return isDict(value) ? value : {};
  } catch {
    return {};
  }
}

export function itemCompleteness(data) {
  if (!isDict(data)) return 0;
  let score = Object.values(data).filter(nonempty).length;
  const practice = practicePayload(data);
  score += ['prompt_zh', 'situation_zh'].filter(k => text(practice[k])).length;
  score += Math.min(practiceAnswerValues(practice).length, 3);
  return score;
}

export const ANSWER_KEYS = ['answers', 'accepted', 'accepted_answers', 'alternatives'];

export function collectAnswerValues(data) {
  const values = [];
  if (isDict(data)) for (const key of ANSWER_KEYS) pushValues(values, data[key]);
  return values;
}

export function mergeItemData(base, extra) {
  const out = isDict(base) ? { ...base } : {};
  extra = isDict(extra) ? extra : {};
  for (const [key, value] of Object.entries(extra)) {
    if (key === 'practice' || ANSWER_KEYS.includes(key)) continue;
    if (!nonempty(out[key]) && nonempty(value)) out[key] = value;
  }
  const answers = uniqueValues([...collectAnswerValues(out), ...collectAnswerValues(extra)], 6);
  if (answers.length) out.answers = answers;
  const basePractice = practicePayload(out);
  const extraPractice = practicePayload(extra);
  if (Object.keys(basePractice).length || Object.keys(extraPractice).length) {
    const practice = { ...basePractice };
    for (const [key, value] of Object.entries(extraPractice)) {
      if (ANSWER_KEYS.includes(key) || key === 'answer') continue;
      if (!nonempty(practice[key]) && nonempty(value)) practice[key] = value;
    }
    const practiceAnswers = uniqueValues([...practiceAnswerValues(basePractice), ...practiceAnswerValues(extraPractice)], 6);
    if (practiceAnswers.length) {
      practice.answers = practiceAnswers;
      if (!text(practice.answer)) practice.answer = practiceAnswers[0];
    }
    out.practice = practice;
  }
  return out;
}

export async function reviewCounts(db) {
  const out = new Map();
  for (const row of await db.all('SELECT item_id, COUNT(*) AS total FROM reviews GROUP BY item_id')) out.set(row.item_id, int(row.total || 0));
  return out;
}

const survivorRank = ([row, data], counts) => [Boolean(counts.get(row.id)), Boolean(row.saved), itemCompleteness(data), -int(row.id)];
const pickSurvivor = (entries, counts) => max(entries.map(e => [survivorRank(e, counts), e]))[1];

export async function dedupeItems(db) {
  const rows = await db.all('SELECT * FROM items WHERE deleted=0 ORDER BY id');
  const counts = await reviewCounts(db);
  const groups = new Map();
  for (const row of rows) {
    const data = itemData(row);
    const entryType = row.entry_type || inferEntryType(data);
    const t = normalizeText(primaryText(data, entryType));
    if (!t) continue;
    const key = JSON.stringify([entryType, row.kind, t]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push([row, data]);
  }
  let removed = 0;
  for (const entries of groups.values()) {
    if (entries.length < 2) continue;
    let [survivorRow, survivorData] = pickSurvivor(entries, counts);
    let changed = false;
    let saved = int(survivorRow.saved || 0);
    let { origin, due } = survivorRow;
    let conversationId = survivorRow.conversation_id;
    let errorType = survivorRow.error_type;
    for (const [row, data] of entries) {
      if (row.id === survivorRow.id) continue;
      if (counts.get(row.id)) continue;
      survivorData = mergeItemData(survivorData, data);
      if (!saved && int(row.saved || 0)) {
        saved = 1;
        due = row.due || due;
      }
      if (row.origin === 'user' || int(row.saved || 0)) origin = 'user';
      conversationId = conversationId || row.conversation_id;
      errorType = errorType || row.error_type;
      await db.run('UPDATE items SET deleted=1 WHERE id=?', [row.id]);
      removed += 1;
      changed = true;
    }
    if (changed) {
      await db.run(
        'UPDATE items SET data=?, saved=?, origin=?, conversation_id=?, error_type=?, due=? WHERE id=?',
        [dumps(survivorData), saved, origin, conversationId, errorType, due, survivorRow.id],
      );
    }
  }
  const remaining = await db.value('SELECT COUNT(*) FROM items WHERE deleted=0');
  return { removed, remaining: int(remaining) };
}

const dedupeKey = (entryType, data, kind = '') => [entryType, kind, normalizeText(primaryText(data, entryType))];
const sameKey = (a, b) => compare(a, b) === 0;

export function inferKind(data) {
  if (isDict(data) && (truthy(data.original) || truthy(data.corrected) || truthy(data.practice))) return 'mistake';
  return 'expression';
}

async function canonicalRow(db, entryType, kind, data) {
  const wanted = dedupeKey(entryType, data, kind);
  if (!wanted[2]) return null;
  const matches = [];
  for (const row of await db.all('SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id', [entryType, kind])) {
    if (sameKey(dedupeKey(entryType, itemData(row), row.kind), wanted)) matches.push([row, itemData(row)]);
  }
  if (!matches.length) return null;
  return pickSurvivor(matches, await reviewCounts(db))[0];
}

export async function createItem(db, payload) {
  const { data } = payload;
  if (!isDict(data)) throw new ApiError('data 必须是对象');
  let entryType = payload.entry_type;
  if (entryType && !['word', 'sentence'].includes(entryType)) throw new ApiError('entry_type 必须是 word / sentence');
  entryType = inferEntryType(data, entryType);
  const kind = payload.kind || inferKind(data);
  if (!['mistake', 'expression'].includes(kind)) throw new ApiError('kind 必须是 mistake / expression');
  const saved = payload.saved === false ? 0 : 1;
  const conversationId = payload.conversation_id ?? null;
  if (conversationId !== null) {
    if (!(await db.get('SELECT id FROM conversations WHERE id=?', [conversationId]))) throw new ApiError('对话不存在', 404);
  }
  const due = addDays(today(), 1);
  const wanted = dedupeKey(entryType, data, kind);
  if (wanted[2]) {
    for (const row of await db.all('SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id', [entryType, kind])) {
      const existing = itemData(row);
      if (!sameKey(dedupeKey(entryType, existing, row.kind), wanted)) continue;
      const merged = mergeItemData(existing, data);
      const rowDue = saved && !row.saved ? due : row.due;
      await db.run(
        'UPDATE items SET data=?, saved=?, due=?, origin=?, conversation_id=?, error_type=? WHERE id=?',
        [dumps(merged), Math.max(saved, int(row.saved || 0)), rowDue,
          saved || row.origin === 'user' ? 'user' : row.origin,
          row.conversation_id || conversationId,
          row.error_type || (kind === 'mistake' ? (data.type ?? null) : null), row.id],
      );
      await dedupeItems(db);
      const canonical = await canonicalRow(db, entryType, kind, merged);
      return itemRow(canonical || await db.get('SELECT * FROM items WHERE id=?', [row.id]));
    }
  }
  const errorType = kind === 'mistake' ? (data.type ?? null) : null;
  await db.run(
    `INSERT INTO items(kind, entry_type, conversation_id, data, error_type, saved, due, created_at, origin)
     VALUES (?,?,?,?,?,?,?,?, 'user')`,
    [kind, entryType, conversationId, dumps(data), errorType, saved, due, now()],
  );
  await dedupeItems(db);
  const canonical = await canonicalRow(db, entryType, kind, data);
  if (canonical) return itemRow(canonical);
  return itemRow(await db.get('SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id DESC LIMIT 1', [entryType, kind]));
}

export async function disputeItem(db, itemId, reason = '') {
  const row = await db.get('SELECT * FROM items WHERE id=?', [itemId]);
  if (!row || row.kind !== 'mistake') throw new ApiError('只有纠错条目可以标记为误判', 404);
  const data = JSON.parse(row.data || '{}');
  data.disputed = { at: now(), reason: slice(str(reason || ''), 0, 200) };
  await db.run('UPDATE items SET data=?, deleted=1 WHERE id=?', [dumps(data), row.id]);
  if (row.conversation_id) {
    const debrief = await db.get('SELECT data FROM debriefs WHERE conversation_id=?', [row.conversation_id]);
    if (debrief) {
      const report = JSON.parse(debrief.data);
      for (const correction of report.corrections || []) {
        if (correction.original === data.original) correction.disputed = true;
      }
      await db.run('UPDATE debriefs SET data=? WHERE conversation_id=?', [dumps(report), row.conversation_id]);
    }
  }
  return { disputed: true, id: row.id };
}

export async function updateItem(db, itemId, data) {
  const row = await db.get('SELECT * FROM items WHERE id=?', [itemId]);
  if (!row) throw new ApiError('条目不存在', 404);
  if ('saved' in data && data.saved !== null && data.saved !== undefined) {
    const saved = data.saved ? 1 : 0;
    let { due } = row;
    if (saved && (!row.saved || row.suspended)) due = addDays(today(), 1);
    const origin = saved ? 'user' : row.origin;
    await db.run('UPDATE items SET saved=?, due=?, origin=?, suspended=0 WHERE id=?', [saved, due, origin, row.id]);
  }
  if ('deleted' in data && data.deleted !== null && data.deleted !== undefined) {
    await db.run('UPDATE items SET deleted=? WHERE id=?', [data.deleted ? 1 : 0, row.id]);
  }
  return itemRow(await db.get('SELECT * FROM items WHERE id=?', [row.id]));
}
