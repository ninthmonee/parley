/** Grammar topic scores, lessons, drills and checking (mirror of services/grammar.py). */
import * as content from '../content/grammar.js';
import { ApiError } from '../core/errors.js';
import { int, isDict, round, slice, sorted, str, truthy } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { addDays, now, today } from '../core/time.js';
import * as llm from '../providers/llm.js';

const dumps = v => JSON.stringify(v);
const GOT = { correct: 1, close: 0.5 };

export async function topicScores(db) {
  const out = {};
  for (const r of await db.all('SELECT * FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id')) {
    const items = JSON.parse(r.items);
    const results = JSON.parse(r.results);
    const per = new Map();
    items.forEach((it, i) => {
      const res = results[String(i)];
      if (!truthy(res)) return;
      const got = GOT[res.verdict] ?? 0;
      if (!per.has(it.topic)) per.set(it.topic, [0, 0]);
      const a = per.get(it.topic);
      a[0] += got;
      a[1] += 1;
    });
    for (const [key, [got, total]] of per) {
      const pct = round(got / total * 100);
      if (!out[key]) out[key] = { attempts: 0, best: 0, last: 0, last_at: '' };
      const t = out[key];
      t.attempts += 1;
      t.last = pct;
      t.last_at = r.finished_at.slice(0, 10);
      if (total >= 3) t.best = Math.max(t.best, pct);
    }
  }
  return out;
}

export async function studyingTopics(db) {
  const scores = await topicScores(db);
  const since = addDays(today(), -14);
  return sorted(Object.entries(scores), kv => kv[1].last_at, true)
    .filter(([, v]) => v.last_at >= since && v.best < 80)
    .map(([k]) => k);
}

export async function recommendedTopics(db, limit = 3) {
  const since = addDays(today(), -30);
  const counts = {};
  for (const r of await db.all(
    `SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0 AND created_at>=? GROUP BY error_type`, [since],
  )) counts[r.error_type] = r.n;
  const scores = await topicScores(db);
  const ranked = [];
  for (const [key, t] of Object.entries(content.TOPIC)) {
    const n = t.error_types.filter(e => e !== 'other').reduce((sum, e) => sum + (counts[e] ?? 0), 0);
    if (n && (scores[key]?.best ?? 0) < 80) ranked.push([n, key]);
  }
  return sorted(ranked, x => x, true).slice(0, limit).map(([, k]) => k);
}

export function topicStatus(score) {
  if (!truthy(score)) return 'new';
  return score.best >= 80 ? 'mastered' : 'learning';
}

export async function grammarSession(db, sid) {
  const row = await db.get('SELECT * FROM grammar_sessions WHERE id=?', [sid]);
  if (!row) throw new ApiError('练习不存在', 404);
  const out = { ...row };
  out.items = JSON.parse(row.items);
  out.results = JSON.parse(row.results);
  out.story = row.story ? JSON.parse(row.story) : null;
  out.topics = [...new Set(out.items.map(i => i.topic))].sort();
  out.title_zh = row.topic in content.TOPIC ? content.TOPIC[row.topic].title_zh : '混合练习';
  return out;
}

export async function lesson(cfg, key, regenerate = false) {
  if (!(key in content.TOPIC)) throw new ApiError('Not found', 404);
  const row = await rt.db.get('SELECT data FROM grammar_lessons WHERE topic=?', [key]);
  if (row && !regenerate) return JSON.parse(row.data);
  const raw = await llm.completeJson(cfg, content.lessonMessages(content.TOPIC[key], cfg.profile, cfg.level), {
    temperature: 0.5, task: 'grammar_lesson', model: cfg.analysis_model || null,
  });
  let cleaned;
  try { cleaned = content.cleanLesson(raw); } catch { throw new ApiError('模型没有返回可用的讲解，请重试。', 502); }
  await rt.db.run('INSERT OR REPLACE INTO grammar_lessons(topic, data, created_at) VALUES (?,?,?)', [key, dumps(cleaned), now()]);
  return cleaned;
}

export async function drill(cfg, topic) {
  let keys;
  if (topic === 'mix') {
    keys = [...new Set([...(await studyingTopics(rt.db)), ...(await recommendedTopics(rt.db))])].slice(0, 4);
    if (!keys.length) keys = ['articles', 'present_perfect', 'modals_polite'];
  } else if (topic in content.TOPIC) {
    keys = [topic];
  } else {
    throw new ApiError('未知的语法专题');
  }
  const recent = [];
  for (const r of await rt.db.all('SELECT items FROM grammar_sessions ORDER BY id DESC LIMIT 6')) {
    recent.push(...JSON.parse(r.items).map(i => i.prompt));
  }
  const topics = keys.map(k => content.TOPIC[k]);
  const raw = await llm.completeJson(cfg, content.exerciseMessages(topics, cfg.profile, cfg.level, recent), {
    temperature: 0.8, task: 'grammar_drill',
  });
  let items;
  try { items = content.cleanItems(raw, keys); } catch { throw new ApiError('模型没有返回可用的题目，请重试。', 502); }
  const cur = await rt.db.run(
    'INSERT INTO grammar_sessions(topic, items, created_at, story) VALUES (?,?,?,?)',
    [topic, dumps(items), now(), dumps(content.cleanStory(raw))],
  );
  return grammarSession(rt.db, cur.lastId);
}

export async function check(cfg, sid, index, answer = '', skip = false) {
  const sess = await grammarSession(rt.db, sid);
  let idx;
  let item;
  try {
    idx = int(index);
    item = sess.items[idx < 0 ? idx + sess.items.length : idx];
    if (!item) throw new Error('range');
  } catch {
    throw new ApiError('题号不对');
  }
  let res;
  if (skip) {
    answer = '';
    res = { verdict: 'wrong', feedback_zh: '', better: item.answers[0], skipped: true };
  } else {
    if (typeof answer !== 'string') throw new ApiError('answer 必须是文本');
    answer = slice(answer.trim(), 0, 600);
    if (!answer) throw new ApiError('answer 不能为空');
    if (content.quickVerdict(item, answer)) {
      res = { verdict: 'correct', feedback_zh: '完全正确。', better: answer };
    } else {
      const raw = await llm.completeJson(cfg, content.checkMessages(item, answer), { temperature: 0.2, task: 'grammar_check', timeout: 60 });
      res = {
        verdict: ['correct', 'close', 'wrong'].includes(raw.verdict) ? raw.verdict : 'close',
        feedback_zh: slice(str(raw.feedback_zh || ''), 0, 500),
        better: slice(str(raw.better || item.answers[0]), 0, 500),
      };
    }
  }
  res.answer = answer;
  await rt.db.tx(async db => {
    const fresh = await grammarSession(db, sid);
    fresh.results[String(idx)] = res;
    await db.run('UPDATE grammar_sessions SET results=? WHERE id=?', [dumps(fresh.results), sid]);
    if (res.verdict !== 'correct') {
      const topic = content.TOPIC[item.topic];
      const promptZh = ['translate', 'situation'].includes(item.type) ? item.prompt : `${item.instruction_zh}：${item.prompt}`;
      const mistake = {
        original: answer, corrected: res.better || item.answers[0], skipped: Boolean(skip),
        type: topic.error_types[0], explanation_zh: res.feedback_zh || item.explanation_zh,
        practice: { prompt_zh: promptZh, answer: item.answers[0], answers: [...item.answers] },
        source: 'grammar', topic: item.topic, turn: 0,
      };
      await db.run(
        `INSERT INTO items(kind, data, error_type, saved, due, created_at) VALUES ('mistake',?,?,1,?,?)`,
        [dumps(mistake), mistake.type, addDays(today(), 1), now()],
      );
    }
  });
  return res;
}

export async function finish(sid) {
  return rt.db.tx(async db => {
    const sess = await grammarSession(db, sid);
    const got = Object.values(sess.results).reduce((sum, r) => sum + (GOT[r.verdict] ?? 0), 0);
    const score = round(got / Math.max(1, sess.items.length) * 100);
    await db.run('UPDATE grammar_sessions SET score=?, finished_at=? WHERE id=?', [score, now(), sid]);
    return grammarSession(db, sid);
  });
}

