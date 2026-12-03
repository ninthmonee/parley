/** Scenario/conversation read models and page payloads (mirror of services/catalog.py). */
import * as grammarContent from '../content/grammar.js';
import * as prompts from '../content/prompts.js';
import * as story from '../content/story.js';
import { ApiError } from '../core/errors.js';
import { floatOr, int, isDict, round, slice, truthy } from '../core/py.js';
import { addDays, now, today } from '../core/time.js';
import * as tts from '../providers/tts.js';
import { attachReview, calibration, dueItems, inferEntryType, reviewLimits, targetRetention } from './review/index.js';
import { speechView } from './speech.js';
import { conversationUsage } from './usage.js';
import { loadConfig } from './settings.js';

export async function speakerFor(db, cid) {
  const row = await db.get('SELECT scenario_id FROM conversations WHERE id=?', [cid]);
  if (!row) throw new ApiError('对话不存在', 404);
  const sc = await getScenario(db, row.scenario_id);
  const p = sc.partner;
  return { kind: 'partner', name: p.name, role: p.role ?? '', gender: p.gender || tts.guessGender(p.name), voice: p.voice ?? '' };
}

export function scenarioRow(row) {
  const data = JSON.parse(row.data);
  Object.assign(data, { id: row.id, day: row.day, custom: Boolean(row.custom) });
  Object.assign(data, {
    series_id: 'series_id' in row ? row.series_id : null,
    episode_no: 'episode_no' in row ? row.episode_no : null,
    challenge: 'challenge' in row ? row.challenge : null,
  });
  return data;
}

export async function newConversation(db, sc, difficulty = null, listening = null) {
  const cfg = await loadConfig();
  if (![1, 2, 3].includes(difficulty)) difficulty = sc.difficulty ?? 2;
  if (listening === null || listening === undefined) {
    const mode = cfg.listening_mode ?? 'sometimes';
    listening = mode === 'always' || (mode === 'sometimes' && Math.random() < 0.3);
  }
  const cur = await db.run(
    'INSERT INTO conversations(scenario_id, day, started_at, difficulty, listening) VALUES (?,?,?,?,?)',
    [sc.id, today(), now(), difficulty, listening ? 1 : 0],
  );
  await db.run("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)", [cur.lastId, sc.opening_line, now()]);
  return cur.lastId;
}

export async function getScenario(db, sid) {
  const row = await db.get('SELECT * FROM scenarios WHERE id=?', [sid]);
  if (!row) throw new ApiError('场景不存在', 404);
  return scenarioRow(row);
}

export async function history(db, cid) {
  const messages = await db.all(
    'SELECT id, role, content, feedback, translation, created_at FROM messages WHERE conversation_id=? ORDER BY id', [cid],
  );
  const recordings = new Map();
  for (const row of await db.all('SELECT * FROM speech_attempts WHERE conversation_id=?', [cid])) recordings.set(row.message_id, speechView(row));
  for (const m of messages) m.speech = recordings.get(m.id) ?? null;
  return messages;
}

export async function getConversation(db, cid) {
  const row = await db.get('SELECT * FROM conversations WHERE id=?', [cid]);
  if (!row) throw new ApiError('对话不存在', 404);
  const conv = { ...row };
  conv.scenario = await getScenario(db, row.scenario_id);
  const msgs = await history(db, cid);
  for (const m of msgs) {
    m.feedback = m.feedback ? JSON.parse(m.feedback) : null;
    m.translation = m.translation ? JSON.parse(m.translation) : null;
  }
  conv.messages = msgs;
  const d = await db.get('SELECT data FROM debriefs WHERE conversation_id=?', [cid]);
  conv.debrief = d ? JSON.parse(d.data) : null;
  if (truthy(conv.debrief)) {
    conv.items = (await db.all('SELECT * FROM items WHERE conversation_id=? AND deleted=0 ORDER BY id', [cid])).map(itemRow);
  }
  conv.usage = await conversationUsage(db, cid);
  return conv;
}

export function itemRow(row) {
  const item = { ...row };
  if (isDict(item.data)) {
    // already parsed
  } else {
    try { item.data = JSON.parse(item.data || '{}'); } catch { item.data = {}; }
  }
  item.saved = Boolean(item.saved);
  item.suspended = Boolean(item.suspended);
  item.entry_type = item.entry_type || inferEntryType(item.data);
  item.stage = int(item.stage || 0);
  item.stability = floatOr(item.stability || 0, 0);
  item.difficulty = floatOr(item.difficulty || 5, 5);
  item.reps = int(item.reps || 0);
  item.lapses = int(item.lapses || 0);
  item.fsrs_state = item.fsrs_state || 'new';
  item.elapsed_days = int(item.elapsed_days || 0);
  item.scheduled_days = int(item.scheduled_days || 0);
  return attachReview(item);
}

export async function weakTypes(db, days = 21, limit = 3) {
  const since = addDays(today(), -days);
  const rows = await db.all(
    `SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0
     AND created_at >= ? GROUP BY error_type ORDER BY n DESC LIMIT ?`, [since, limit],
  );
  return rows.map(r => `${prompts.ERROR_TYPES[r.error_type] ?? r.error_type} (${r.error_type})`);
}

export async function startConversation(db, scenarioId, difficulty = null) {
  const sc = await getScenario(db, scenarioId);
  const existing = await db.get(
    "SELECT id FROM conversations WHERE scenario_id=? AND status='active' ORDER BY id DESC LIMIT 1", [scenarioId],
  );
  if (existing && sc.series_id) return { id: existing.id };
  return { id: await newConversation(db, sc, difficulty) };
}

export async function todayPage(db, cfg) {
  const grammarService = await import('./grammar.js');
  const learner = await import('./learner.js');
  const series = await import('./series.js');
  const stats = await import('./stats/index.js');
  const day = today();
  const scs = (await db.all(
    'SELECT * FROM scenarios WHERE day=? AND series_id IS NULL AND challenge IS NULL ORDER BY custom, id', [day],
  )).map(scenarioRow);
  const conv = new Map();
  for (const r of await db.all('SELECT id, scenario_id, status FROM conversations WHERE day=? ORDER BY id', [day])) conv.set(r.scenario_id, r);
  for (const s of scs) {
    const c = conv.get(s.id);
    s.conversation = c ? { id: c.id, status: c.status } : null;
  }
  const learnerProfile = await learner.buildProfile(db, cfg);
  const studying = await grammarService.studyingTopics(db);
  const pick = [...studying, ...(await grammarService.recommendedTopics(db))].slice(0, 1);
  let grammarPick = null;
  if (pick.length) grammarPick = { ...grammarContent.TOPIC[pick[0]], reason: studying.includes(pick[0]) ? 'studying' : 'errors' };
  const ser = await series.activeSeries(db);
  let seriesBrief = null;
  if (ser) {
    const nxt = ser.episodes.find(e => e.no === ser.next) ?? null;
    seriesBrief = { id: ser.id, title_zh: ser.title_zh, title: ser.title, done: ser.done, total: ser.episodes.length, next: nxt };
  }
  return {
    date: day, scenarios: scs, due: (await dueItems(db, 200)).length,
    streak: await stats.practiceStreak(db), grammar: grammarPick, series: seriesBrief,
    challenges: await series.challenges(db), provider: cfg.provider,
    profile_set: Object.values(cfg.profile).some(truthy), level: cfg.level,
    learner_profile: learnerProfile,
  };
}

export async function seriesIndex(db) {
  const { seriesRow } = await import('./series.js');
  const rows = await db.all('SELECT id FROM series ORDER BY id DESC');
  const out = [];
  for (const r of rows) out.push(await seriesRow(db, r.id));
  return { series: out, premises: story.PREMISES.map(([key, title]) => ({ key, title_zh: title })) };
}

export async function challengesPage(db) {
  const { challenges, goodConversations } = await import('./series.js');
  return { challenges: await challenges(db), good: await goodConversations(db) };
}

export async function grammarOverview(db) {
  const g = await import('./grammar.js');
  const scores = await g.topicScores(db);
  const lessons = new Set((await db.all('SELECT topic FROM grammar_lessons')).map(r => r.topic));
  const topics = [];
  for (const [k, t] of Object.entries(grammarContent.TOPIC)) {
    const score = scores[k];
    topics.push({
      ...t, ...(score ?? { attempts: 0, best: 0, last: 0, last_at: '' }),
      status: g.topicStatus(score), lesson_ready: lessons.has(k),
    });
  }
  const recent = [];
  for (const r of await db.all('SELECT id FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 8')) {
    const s = await g.grammarSession(db, r.id);
    recent.push({ id: s.id, topic: s.topic, title_zh: s.title_zh, score: s.score, finished_at: s.finished_at });
  }
  return {
    groups: grammarContent.GROUPS, topics,
    recommended: await g.recommendedTopics(db), studying: await g.studyingTopics(db), recent,
  };
}

export async function topicDetail(db, key) {
  const g = await import('./grammar.js');
  if (!(key in grammarContent.TOPIC)) throw new ApiError('Not found', 404);
  const row = await db.get('SELECT data FROM grammar_lessons WHERE topic=?', [key]);
  const score = (await g.topicScores(db))[key] ?? null;
  return {
    topic: grammarContent.TOPIC[key], lesson: row ? JSON.parse(row.data) : null,
    score, status: g.topicStatus(score), ex_types: grammarContent.EX_TYPES,
  };
}

export async function historyPage(db) {
  const out = [];
  for (const r of await db.all(
    `SELECT c.*, s.data sdata, d.data ddata,
     (SELECT COUNT(*) FROM messages WHERE conversation_id=c.id AND role='user') turns,
     (SELECT COALESCE(SUM(total_tokens), 0) FROM usage_events WHERE conversation_id=c.id) tokens,
     (SELECT COALESCE(SUM(chars), 0) FROM usage_events WHERE conversation_id=c.id) chars,
     (SELECT COALESCE(SUM(cost), 0) FROM usage_events WHERE conversation_id=c.id AND priced=1) cost,
     (SELECT COUNT(*) FROM usage_events WHERE conversation_id=c.id AND priced=0) unpriced
     FROM conversations c JOIN scenarios s ON s.id=c.scenario_id
     LEFT JOIN debriefs d ON d.conversation_id=c.id ORDER BY c.id DESC LIMIT 300`,
  )) {
    const sc = JSON.parse(r.sdata);
    out.push({
      id: r.id, day: r.day, status: r.status, turns: r.turns, episode: sc.episode ?? null, difficulty: r.difficulty,
      title: sc.title, title_zh: sc.title_zh, category: sc.category, partner: sc.partner,
      scores: r.ddata ? JSON.parse(r.ddata).scores : null,
      tokens: r.tokens, chars: r.chars, cost: round(floatOr(r.cost || 0, 0), 6), unpriced: r.unpriced,
    });
  }
  return { conversations: out };
}

export async function reviewPage(db, entryType = 'all', cfg = null) {
  if (entryType === null || entryType === undefined || entryType === '') entryType = 'all';
  if (!['word', 'sentence', 'all'].includes(entryType)) throw new ApiError('type 必须是 word / sentence / all');
  const nowValue = now();
  const counts = {};
  for (const key of ['word', 'sentence']) {
    const total = await db.value('SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND entry_type=?', [key]);
    const due = await db.value('SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND entry_type=? AND due<=?', [key, nowValue]);
    const suspended = await db.value('SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND suspended=1 AND entry_type=?', [key]);
    counts[key] = { due, total, suspended };
  }
  const selected = entryType === 'all' ? null : entryType;
  const limits = await reviewLimits(db, cfg);
  const target = targetRetention(cfg);
  const items = await dueItems(db, 200, selected, limits.new_remaining, limits.review_remaining, target);
  const total = entryType === 'all' ? counts.word.due + counts.sentence.due : counts[entryType].due;
  return {
    items, total, queue_total: items.length, counts, limits,
    target_retention: target, calibration: await calibration(db, target),
  };
}

async function itemCounts(db) {
  const filters = {
    all: 'deleted=0',
    word: "deleted=0 AND entry_type='word'",
    sentence: "deleted=0 AND entry_type='sentence'",
    mistake: "deleted=0 AND entry_type='sentence' AND kind='mistake'",
    expression: "deleted=0 AND entry_type='sentence' AND kind='expression'",
  };
  const out = {};
  for (const [key, where] of Object.entries(filters)) out[key] = await db.value(`SELECT COUNT(*) FROM items WHERE ${where}`);
  return out;
}

const escapeLike = t => t.replaceAll('\\', '\\\\').replaceAll('%', '\\%').replaceAll('_', '\\_');

async function searchClause(db, query) {
  const hasFts = await db.get("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items_fts'");
  if (hasFts && Array.from(query).length >= 3) {
    return ['id IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)', ['"' + query.replaceAll('"', '""') + '"']];
  }
  const pattern = '%' + escapeLike(query.toLowerCase()) + '%';
  if (hasFts) return ["id IN (SELECT rowid FROM items_fts WHERE LOWER(body) LIKE ? ESCAPE '\\')", [pattern]];
  return ["(LOWER(COALESCE(data, '')) LIKE ? ESCAPE '\\' OR LOWER(COALESCE(error_type, '')) LIKE ? ESCAPE '\\')", [pattern, pattern]];
}

export async function itemsPage(db, { limit = 50, offset = 0, q = '', kind = '', entryType = '' } = {}) {
  try { limit = int(limit); } catch { limit = 50; }
  try { offset = int(offset); } catch { offset = 0; }
  limit = Math.max(1, Math.min(200, limit));
  offset = Math.max(0, offset);
  const where = ['deleted=0'];
  const params = [];
  if (kind) { where.push('kind=?'); params.push(kind); }
  if (entryType) { where.push('entry_type=?'); params.push(entryType); }
  const query = slice(String(q || '').trim(), 0, 200);
  if (query) {
    const [clause, values] = await searchClause(db, query);
    where.push(clause);
    params.push(...values);
  }
  const clause = where.join(' AND ');
  const total = await db.value(`SELECT COUNT(*) FROM items WHERE ${clause}`, params);
  const rows = await db.all(`SELECT * FROM items WHERE ${clause} ORDER BY id DESC LIMIT ? OFFSET ?`, [...params, limit, offset]);
  return { items: rows.map(itemRow), total, counts: await itemCounts(db), error_types: prompts.ERROR_TYPES };
}

export async function statsPage(db) {
  const { stats } = await import('./stats/index.js');
  return { ...(await stats(db)), error_types: prompts.ERROR_TYPES };
}

export async function calendarPage(db, month = null) {
  const { calendarMonth } = await import('./stats/index.js');
  return calendarMonth(db, month);
}
