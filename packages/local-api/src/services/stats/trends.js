/** Weekly report and trends (mirror of services/stats/trends.py). */
import { floatOr, int, round, sorted } from '../../core/py.js';
import { addDays, daysBetween, today, weekday } from '../../core/time.js';
import { expressionText, matchablePhrase, normalizedPhrase, reuseMatches } from './transfer.js';

export const emptySpeech = () => ({ samples: 0, avg_wpm: 0, avg_pauses: 0, avg_fillers: 0 });
const f = v => floatOr(v || 0, 0);

export function speechSummaryRow(row) {
  if (!row) return emptySpeech();
  return {
    samples: int(row.samples || 0), avg_wpm: round(f(row.avg_wpm), 1),
    avg_pauses: round(f(row.avg_pauses), 1), avg_fillers: round(f(row.avg_fillers), 1),
  };
}

const validDay = d => { try { daysBetween(d, d); return /^\d{4}-\d{2}-\d{2}$/.test(d); } catch { return false; } };
const weekStartOf = day => addDays(day, -weekday(day));

async function speechBetween(db, start, end) {
  return speechSummaryRow(await db.get(
    `SELECT COUNT(*) samples, AVG(wpm) avg_wpm, AVG(pauses) avg_pauses, AVG(fillers) avg_fillers
     FROM speech_attempts WHERE created_at>=? AND created_at<?`, [start, end],
  ));
}

async function reviewBetween(db, start, end) {
  const row = await db.get(
    `SELECT COUNT(*) reviewed, COALESCE(SUM(CASE WHEN result IN ('good','easy') THEN 1 ELSE 0 END), 0) retained
     FROM reviews WHERE reviewed_at>=? AND reviewed_at<?`, [start, end],
  );
  const reviewed = int(row.reviewed || 0);
  const retained = int(row.retained || 0);
  return { reviewed, retained, rate: reviewed ? round(retained / reviewed, 3) : 0 };
}

async function mistakesBetween(db, start, end) {
  const total = await db.value(`SELECT COUNT(*) FROM items WHERE kind='mistake' AND deleted=0 AND created_at>=? AND created_at<?`, [start, end]);
  const recurring = await db.value(
    `SELECT COUNT(*) FROM items i
     WHERE i.kind='mistake' AND i.deleted=0 AND i.created_at>=? AND i.created_at<?
       AND i.error_type IS NOT NULL AND i.error_type<>''
       AND EXISTS (SELECT 1 FROM items p WHERE p.kind='mistake' AND p.deleted=0 AND p.error_type=i.error_type
         AND p.created_at<i.created_at AND p.conversation_id<>i.conversation_id)`, [start, end],
  );
  return { mistakes: int(total || 0), recurring: int(recurring || 0) };
}

async function expressionReuseBetween(db, start, end) {
  const phrases = [];
  for (const row of await db.all(
    `SELECT id, conversation_id, data, created_at FROM items
     WHERE kind='expression' AND saved=1 AND deleted=0 AND created_at<? ORDER BY created_at, id`, [end],
  )) {
    let data;
    try { data = JSON.parse(row.data); } catch { continue; }
    const phrase = matchablePhrase(expressionText(data));
    if (phrase) phrases.push({ created_at: row.created_at || '', phrase });
  }
  const messages = [];
  for (const row of await db.all(
    `SELECT content, created_at FROM messages WHERE role='user' AND created_at>=? AND created_at<? ORDER BY created_at, id`, [start, end],
  )) {
    const t = normalizedPhrase(row.content);
    if (t) messages.push({ text: t, created_at: row.created_at || '' });
  }
  const reused = reuseMatches(phrases, messages).filter(m => m.length).length;
  const total = phrases.length;
  return { total, reused, rate: total ? round(reused / total, 3) : 0 };
}

async function periodMetrics(db, start, end) {
  const endExclusive = addDays(end, 1);
  const sessions = await db.value(
    `SELECT COUNT(*) FROM conversations c LEFT JOIN debriefs d ON d.conversation_id=c.id
     WHERE c.status='done' AND COALESCE(c.finished_at, d.created_at)>=? AND COALESCE(c.finished_at, d.created_at)<?`, [start, endExclusive],
  );
  const activeDays = await db.value(
    `SELECT COUNT(DISTINCT substr(created_at,1,10)) FROM messages WHERE role='user' AND created_at>=? AND created_at<?`, [start, endExclusive],
  );
  const review = await reviewBetween(db, start, endExclusive);
  const mistakes = await mistakesBetween(db, start, endExclusive);
  const reuse = await expressionReuseBetween(db, start, endExclusive);
  const speech = await speechBetween(db, start, endExclusive);
  return {
    start, end, sessions: int(sessions || 0), active_days: int(activeDays || 0),
    reviewed: review.reviewed, retained: review.retained, review_retention_rate: review.rate,
    mistakes: mistakes.mistakes, recurring: mistakes.recurring,
    expression_reuse_rate: reuse.rate, expression_reuse_total: reuse.total, expression_reuse_count: reuse.reused, speech,
  };
}

export async function weeklyReport(db) {
  const end = today();
  const start = addDays(end, -6);
  const previousEnd = addDays(start, -1);
  const previousStart = addDays(previousEnd, -6);
  const current = await periodMetrics(db, start, end);
  const previous = await periodMetrics(db, previousStart, previousEnd);
  const delta = {};
  for (const key of ['sessions', 'reviewed', 'review_retention_rate', 'mistakes', 'recurring', 'expression_reuse_rate']) {
    delta[key] = round(f(current[key]) - f(previous[key]), 3);
  }
  for (const key of ['avg_wpm', 'avg_pauses', 'avg_fillers']) delta[key] = round(f(current.speech[key]) - f(previous.speech[key]), 1);
  const retention = round(f(current.review_retention_rate) * 100);
  let summary = `本周完成 ${current.sessions} 场对话，复习 ${current.reviewed} 次（保留率 ${retention}%），记录 ${current.mistakes} 处错误。`;
  if (previous.reviewed) summary += `上周复习 ${previous.reviewed} 次，保留率 ${round(f(previous.review_retention_rate) * 100)}%。`;
  return { current, previous, delta, summary_zh: summary };
}

export async function errorTypeTrend(db, weeks = 8) {
  const currentStart = weekStartOf(today());
  const firstStart = addDays(currentStart, -7 * (weeks - 1));
  const buckets = new Map();
  for (let i = 0; i < weeks; i += 1) buckets.set(addDays(firstStart, 7 * i), {});
  for (const row of await db.all(
    `SELECT substr(created_at,1,10) day, error_type, COUNT(*) n FROM items
     WHERE kind='mistake' AND deleted=0 AND error_type IS NOT NULL AND error_type<>'' AND created_at>=?
     GROUP BY day, error_type`, [firstStart],
  )) {
    if (!validDay(row.day)) continue;
    const ws = weekStartOf(row.day);
    if (buckets.has(ws)) {
      const b = buckets.get(ws);
      b[row.error_type] = (b[row.error_type] ?? 0) + int(row.n || 0);
    }
  }
  return [...buckets.keys()].sort().map(ws => {
    const types = buckets.get(ws);
    return { week_start: ws, week_end: addDays(ws, 6), total: Object.values(types).reduce((a, b) => a + b, 0), types };
  });
}

export async function masteryStats(db, fixedAfterDays = 30) {
  let items = [];
  const cutoff = addDays(today(), -fixedAfterDays);
  for (const row of await db.all(
    `SELECT error_type, MIN(created_at) first_at, MAX(created_at) last_at, COUNT(DISTINCT conversation_id) appearances
     FROM items WHERE kind='mistake' AND deleted=0 AND error_type IS NOT NULL AND error_type<>'' GROUP BY error_type`,
  )) {
    const firstDay = (row.first_at || '').slice(0, 10);
    const lastDay = (row.last_at || '').slice(0, 10);
    let days = 0;
    if (validDay(firstDay) && validDay(lastDay)) days = Math.max(0, daysBetween(lastDay, firstDay));
    const fixed = Boolean(lastDay) && lastDay < cutoff;
    const appearances = int(row.appearances || 0);
    items.push({
      type: row.error_type, first_at: firstDay, last_at: lastDay, days, appearances, fixed,
      status: fixed ? 'fixed' : (appearances >= 2 ? 'recurring' : 'observing'),
    });
  }
  const fixedItems = items.filter(i => i.fixed);
  items = sorted(items, i => [-i.days, i.type]);
  const average = fixedItems.length ? round(fixedItems.reduce((n, i) => n + i.days, 0) / fixedItems.length, 1) : 0;
  return { avg_mastery_days: average, mastered_types: fixedItems.length, observed_types: items.length, items: items.slice(0, 12) };
}

export async function reviewRetention(db, weeks = 8) {
  const cutoff = addDays(today(), -89);
  const rows = await db.all('SELECT reviewed_at, result FROM reviews WHERE reviewed_at>=? ORDER BY reviewed_at', [cutoff]);
  const reviewed = rows.length;
  const retained = rows.filter(r => ['good', 'easy'].includes(r.result)).length;
  const currentStart = weekStartOf(today());
  const buckets = new Map();
  for (let i = weeks - 1; i >= 0; i -= 1) buckets.set(addDays(currentStart, -7 * i), { reviewed: 0, retained: 0 });
  for (const row of rows) {
    const day = (row.reviewed_at || '').slice(0, 10);
    if (!validDay(day)) continue;
    const ws = weekStartOf(day);
    if (buckets.has(ws)) {
      buckets.get(ws).reviewed += 1;
      if (['good', 'easy'].includes(row.result)) buckets.get(ws).retained += 1;
    }
  }
  const weekly = [...buckets.keys()].sort().map(ws => {
    const item = buckets.get(ws);
    return { week_start: ws, reviewed: item.reviewed, retained: item.retained, rate: item.reviewed ? round(item.retained / item.reviewed, 3) : 0 };
  });
  return { reviewed, retained, rate: reviewed ? round(retained / reviewed, 3) : 0, weeks: weekly };
}

export function avgSpeech(rows) {
  const samples = rows.length;
  if (!samples) return emptySpeech();
  const avg = key => round(rows.reduce((n, r) => n + f(r[key]), 0) / samples, 1);
  return { samples, avg_wpm: avg('wpm'), avg_pauses: avg('pauses'), avg_fillers: avg('fillers') };
}

export async function speechStats(db, weeks = 8) {
  const currentStart = weekStartOf(today());
  const firstStart = addDays(currentStart, -7 * (weeks - 1));
  const rows = await db.all(
    'SELECT substr(created_at,1,10) day, wpm, pauses, fillers FROM speech_attempts WHERE created_at>=? ORDER BY created_at', [firstStart],
  );
  const buckets = new Map();
  for (let i = 0; i < weeks; i += 1) buckets.set(addDays(firstStart, 7 * i), []);
  for (const row of rows) {
    if (!validDay(row.day)) continue;
    const ws = weekStartOf(row.day);
    if (!buckets.has(ws)) buckets.set(ws, []);
    buckets.get(ws).push(row);
  }
  const weekly = [...buckets.keys()].sort().map(ws => ({ week_start: ws, ...avgSpeech(buckets.get(ws)), samples: buckets.get(ws).length }));
  return { ...avgSpeech(rows), weekly };
}

async function conversationSpeechRow(db, cid) {
  return speechSummaryRow(await db.get(
    `SELECT COUNT(*) samples, AVG(wpm) avg_wpm, AVG(pauses) avg_pauses, AVG(fillers) avg_fillers FROM speech_attempts WHERE conversation_id=?`, [cid],
  ));
}

export async function conversationSpeech(db, cid) {
  const current = await conversationSpeechRow(db, cid);
  const scenario = await db.get('SELECT scenario_id FROM conversations WHERE id=?', [cid]);
  let previous = emptySpeech();
  let previousId = null;
  if (scenario) {
    const row = await db.get(
      `SELECT c.id FROM conversations c JOIN speech_attempts s ON s.conversation_id=c.id
       WHERE c.scenario_id=? AND c.id<? GROUP BY c.id ORDER BY c.id DESC LIMIT 1`, [scenario.scenario_id, cid],
    );
    if (row) {
      previousId = row.id;
      previous = await conversationSpeechRow(db, previousId);
    }
  }
  const delta = {};
  for (const key of ['avg_wpm', 'avg_pauses', 'avg_fillers']) {
    delta[key] = current.samples && previous.samples ? round(f(current[key]) - f(previous[key]), 1) : null;
  }
  return { current, previous, previous_conversation_id: previousId, delta };
}
