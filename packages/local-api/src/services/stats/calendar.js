/** Practice calendar (mirror of services/stats/practice_calendar.py). */
import { today } from '../../core/time.js';

export async function calendarMonth(db, month = null) {
  let first;
  if (month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)) first = `${month}-01`;
  else first = today().slice(0, 8) + '01';
  const y = Number(first.slice(0, 4));
  const m = Number(first.slice(5, 7));
  const nxt = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`;
  const lo = first;
  const hi = nxt;
  const days = {};
  const day = key => {
    if (!days[key]) days[key] = { sentences: 0, conversations: [], reviews: 0, grammar: 0 };
    return days[key];
  };
  for (const r of await db.all(
    `SELECT substr(created_at,1,10) d, COUNT(*) n FROM messages WHERE role='user' AND created_at>=? AND created_at<? GROUP BY d`, [lo, hi],
  )) day(r.d).sentences = r.n;
  for (const r of await db.all(
    `SELECT substr(reviewed_at,1,10) d, COUNT(*) n FROM reviews WHERE reviewed_at>=? AND reviewed_at<? GROUP BY d`, [lo, hi],
  )) day(r.d).reviews = r.n;
  for (const r of await db.all(
    `SELECT substr(finished_at,1,10) d, COUNT(*) n FROM grammar_sessions WHERE finished_at>=? AND finished_at<? GROUP BY d`, [lo, hi],
  )) day(r.d).grammar = r.n;
  for (const r of await db.all(
    `SELECT c.id, c.day, c.status, c.difficulty, s.data sdata, d.data ddata,
       (SELECT COUNT(*) FROM messages WHERE conversation_id=c.id AND role='user') turns
     FROM conversations c JOIN scenarios s ON s.id=c.scenario_id LEFT JOIN debriefs d ON d.conversation_id=c.id
     WHERE c.day>=? AND c.day<? ORDER BY c.id`, [lo, hi],
  )) {
    if (!r.turns && r.status !== 'done') continue;
    const sc = JSON.parse(r.sdata);
    day(r.day).conversations.push({
      id: r.id, status: r.status, title: sc.title ?? null, title_zh: sc.title_zh ?? null, category: sc.category ?? null,
      partner: (sc.partner || {}).name ?? null, turns: r.turns, difficulty: r.difficulty, episode: sc.episode ?? null,
      scores: r.ddata ? JSON.parse(r.ddata).scores : null,
    });
  }
  const starts = [];
  for (const sql of [
    "SELECT MIN(created_at) FROM messages WHERE role='user'", 'SELECT MIN(reviewed_at) FROM reviews', 'SELECT MIN(finished_at) FROM grammar_sessions',
  ]) {
    const v = await db.value(sql);
    if (v) starts.push(v);
  }
  const values = Object.values(days);
  return {
    month: first.slice(0, 7), today: today(),
    first_month: starts.length ? starts.reduce((a, b) => (b < a ? b : a)).slice(0, 7) : today().slice(0, 7),
    days,
    summary: {
      practice_days: values.filter(v => v.sentences).length,
      sentences: values.reduce((n, v) => n + v.sentences, 0),
      conversations: values.reduce((n, v) => n + v.conversations.filter(c => c.status === 'done').length, 0),
      reviews: values.reduce((n, v) => n + v.reviews, 0),
      grammar: values.reduce((n, v) => n + v.grammar, 0),
    },
  };
}
