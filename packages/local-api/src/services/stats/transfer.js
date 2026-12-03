/** Learning transfer (mirror of services/stats/transfer.py). */
import { round, slice, sorted } from '../../core/py.js';
import { addDays, daysBetween, today } from '../../core/time.js';

const bisectLeft = (list, x) => { let lo = 0; let hi = list.length; while (lo < hi) { const mid = (lo + hi) >> 1; if (list[mid] < x) lo = mid + 1; else hi = mid; } return lo; };
const bisectRight = (list, x) => { let lo = 0; let hi = list.length; while (lo < hi) { const mid = (lo + hi) >> 1; if (x < list[mid]) hi = mid; else lo = mid + 1; } return lo; };

export async function transferStats(db, windowDays = 30) {
  const events = new Map();
  for (const row of await db.all(
    `SELECT error_type, conversation_id, MIN(created_at) first_at, MAX(created_at) last_at, COUNT(*) n
     FROM items WHERE kind='mistake' AND deleted=0 AND error_type IS NOT NULL AND error_type<>''
       AND conversation_id IS NOT NULL
     GROUP BY error_type, conversation_id ORDER BY first_at, conversation_id`,
  )) {
    if (!events.has(row.error_type)) events.set(row.error_type, new Map());
    events.get(row.error_type).set(row.conversation_id, { first_at: row.first_at || '', last_at: row.last_at || '', count: Number(row.n || 0) });
  }
  const cutoff = addDays(today(), -windowDays);
  let byType = [];
  let totalAppearances = 0;
  let totalRecurred = 0;
  let fixedTypes = [];
  for (const [errorType, conversations] of events) {
    const ordered = sorted([...conversations.entries()], item => [item[1].first_at, item[0]]);
    const appearances = ordered.length;
    const recurred = Math.max(0, appearances - 1);
    const firstAt = ordered.length ? ordered[0][1].first_at : '';
    const lastAt = ordered.reduce((m, item) => (item[1].last_at > m ? item[1].last_at : m), '');
    const lastDay = lastAt.slice(0, 10);
    const since = daysSince(lastDay);
    totalAppearances += appearances;
    totalRecurred += recurred;
    let status;
    if (lastDay && lastDay < cutoff) status = 'fixed';
    else if (appearances >= 2) status = 'recurring';
    else status = 'observing';
    const recent = [...new Set(ordered.filter(i => i[1].last_at).map(i => i[1].last_at.slice(0, 10)))].sort().slice(-5);
    byType.push({
      type: errorType, appearances, recurred, rate: appearances ? round(recurred / appearances, 3) : 0,
      first_at: firstAt.slice(0, 10), last_at: lastDay, days_since: since, status, recent,
    });
    if (status === 'fixed') fixedTypes.push({ type: errorType, last_at: lastDay, appearances, days_since: since, status });
  }
  byType = sorted(byType, i => [-i.appearances, i.type]);
  fixedTypes = sorted(fixedTypes, i => i.last_at, true);
  const tracked = byType.filter(i => i.appearances >= 2);
  return {
    window_days: windowDays, total_mistakes: totalAppearances, repeated: totalRecurred,
    recurrence_rate: totalAppearances ? round(totalRecurred / totalAppearances, 3) : 0,
    types_tracked: tracked.length, types_fixed: fixedTypes.length,
    by_type: byType.slice(0, 8), fixed_types: fixedTypes.slice(0, 5),
    expression_reuse: await expressionReuse(db), review_recurrence: await reviewRecurrence(db),
  };
}

export function daysSince(day) {
  if (!day) return 0;
  try { return Math.max(0, daysBetween(today(), day.slice(0, 10))); } catch { return 0; }
}

export function normalizedPhrase(t) {
  let v = String(t ?? '').normalize('NFKC').toLowerCase();
  v = v.replaceAll('’', "'").replaceAll('‘', "'");
  v = v.replace(/[^0-9a-z一-鿿' ]+/g, ' ');
  return v.replace(/\s+/g, ' ').trim();
}

export function expressionText(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return '';
  for (const key of ['en', 'corrected', 'text', 'answer', 'term', 'word', 'headword']) {
    const v = data[key];
    if (typeof v === 'string' && v.trim()) return slice(v.trim(), 0, 300);
  }
  const practice = data.practice;
  if (practice && typeof practice === 'object' && !Array.isArray(practice)) {
    for (const key of ['answer', 'corrected', 'en']) {
      const v = practice[key];
      if (typeof v === 'string' && v.trim()) return slice(v.trim(), 0, 300);
    }
  }
  return '';
}

export function matchablePhrase(t) {
  const phrase = normalizedPhrase(t);
  const n = Array.from(phrase).length;
  if (n < 6) return '';
  if (phrase.split(/\s+/).filter(Boolean).length === 1 && n < 7) return '';
  return phrase;
}

export const phraseIn = (phrase, t) => Boolean(phrase) && ` ${t} `.includes(` ${phrase} `);

export function reuseMatches(phrases, messages) {
  const postings = new Map();
  messages.forEach((message, position) => {
    for (const word of new Set(message.text.split(/\s+/).filter(Boolean))) {
      if (!postings.has(word)) postings.set(word, []);
      postings.get(word).push(position);
    }
  });
  const times = messages.map(m => m.created_at);
  return phrases.map(item => {
    const words = item.phrase.split(/\s+/).filter(Boolean);
    let rarest = [];
    if (words.length) {
      rarest = null;
      for (const w of words) {
        const list = postings.get(w) || [];
        if (rarest === null || list.length < rarest.length) rarest = list;
      }
    }
    const firstLater = bisectRight(times, item.created_at);
    return rarest.slice(bisectLeft(rarest, firstLater)).map(p => messages[p]).filter(m => phraseIn(item.phrase, m.text));
  });
}

export async function expressionReuse(db) {
  const phrases = [];
  for (const row of await db.all(
    `SELECT id, conversation_id, data, created_at FROM items
     WHERE kind='expression' AND saved=1 AND deleted=0 ORDER BY created_at, id`,
  )) {
    let data;
    try { data = JSON.parse(row.data); } catch { continue; }
    const t = expressionText(data);
    const phrase = matchablePhrase(t);
    if (!phrase) continue;
    phrases.push({ id: row.id, conversation_id: row.conversation_id, text: t, phrase, created_at: row.created_at || '' });
  }
  if (!phrases.length) return { total: 0, reused: 0, rate: 0, items: [] };
  const stamps = phrases.map(i => i.created_at).filter(Boolean);
  const earliest = stamps.length ? stamps.reduce((a, b) => (b < a ? b : a)) : '';
  const messages = [];
  if (earliest) {
    for (const row of await db.all(
      `SELECT id, conversation_id, content, created_at FROM messages WHERE role='user' AND created_at>=? ORDER BY created_at, id`, [earliest],
    )) {
      const normalized = normalizedPhrase(row.content);
      if (normalized) messages.push({ conversation_id: row.conversation_id, text: normalized, created_at: row.created_at || '' });
    }
  }
  let items = [];
  let reusedTotal = 0;
  reuseMatches(phrases, messages).forEach((matches, i) => {
    const item = phrases[i];
    const reused = matches.length > 0;
    reusedTotal += reused ? 1 : 0;
    items.push({
      id: item.id, text: item.text, reused, count: matches.length,
      first_at: matches.length ? matches[0].created_at.slice(0, 10) : '',
      last_at: matches.length ? matches[matches.length - 1].created_at.slice(0, 10) : '',
      conversation_id: item.conversation_id,
    });
  });
  items = sorted(items, i => [-Number(i.reused), -i.count, i.id]);
  const total = items.length;
  return { total, reused: reusedTotal, rate: total ? round(reusedTotal / total, 3) : 0, items: items.slice(0, 20) };
}

export async function reviewRecurrence(db) {
  const reviewed = await db.all(
    `SELECT i.id, i.error_type, i.conversation_id, i.created_at, MIN(r.reviewed_at) reviewed_at
     FROM items i JOIN reviews r ON r.item_id=i.id
     WHERE i.kind='mistake' AND i.deleted=0 AND i.error_type IS NOT NULL AND i.error_type<>''
     GROUP BY i.id ORDER BY reviewed_at`,
  );
  const laterByType = new Map();
  for (const item of await db.all(
    `SELECT id, error_type, conversation_id, created_at FROM items
     WHERE kind='mistake' AND deleted=0 AND error_type IS NOT NULL AND error_type<>'' ORDER BY created_at, id`,
  )) {
    if (!laterByType.has(item.error_type)) laterByType.set(item.error_type, []);
    laterByType.get(item.error_type).push(item);
  }
  const createdByType = new Map([...laterByType].map(([k, rows]) => [k, rows.map(r => r.created_at || '')]));
  const byType = new Map();
  let totalReviewed = 0;
  let totalRecurrent = 0;
  for (const row of reviewed) {
    const reviewedAt = row.reviewed_at || '';
    if (!reviewedAt) continue;
    totalReviewed += 1;
    if (!byType.has(row.error_type)) byType.set(row.error_type, { reviewed: 0, recurrent: 0, last_at: '' });
    const info = byType.get(row.error_type);
    info.reviewed += 1;
    const sameType = laterByType.get(row.error_type) || [];
    const start = bisectRight(createdByType.get(row.error_type) || [], reviewedAt);
    let latest = null;
    for (let i = sameType.length - 1; i >= start; i -= 1) {
      const item = sameType[i];
      if (item.id !== row.id && item.conversation_id !== row.conversation_id) { latest = item; break; }
    }
    if (latest !== null) {
      totalRecurrent += 1;
      info.recurrent += 1;
      const c = latest.created_at || '';
      if (c > info.last_at) info.last_at = c;
    }
  }
  let rows = [...byType].map(([errorType, info]) => ({
    type: errorType, reviewed: info.reviewed, recurrent: info.recurrent,
    rate: info.reviewed ? round(info.recurrent / info.reviewed, 3) : 0, last_at: info.last_at.slice(0, 10),
  }));
  rows = sorted(rows, i => [-i.recurrent, -i.reviewed, i.type]);
  return {
    reviewed_items: totalReviewed, recurrent_items: totalRecurrent,
    rate: totalReviewed ? round(totalRecurrent / totalReviewed, 3) : 0, by_type: rows.slice(0, 8),
  };
}
