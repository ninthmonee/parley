/** Headline progress numbers (mirror of services/stats/overview.py). */
import { addDays, today } from '../../core/time.js';
import { transferStats } from './transfer.js';
import {
  emptySpeech, errorTypeTrend, masteryStats, reviewRetention, speechStats, speechSummaryRow, weeklyReport,
} from './trends.js';

export const RECENT_SESSIONS = 20;

export function streak(daysSet) {
  let d = today();
  let n = 0;
  if (!daysSet.has(d)) d = addDays(d, -1);
  while (daysSet.has(d)) {
    n += 1;
    d = addDays(d, -1);
  }
  return n;
}

const activeDays = async db => new Set((await db.all("SELECT DISTINCT substr(created_at,1,10) d FROM messages WHERE role='user'")).map(r => r.d));

export async function practiceStreak(db) {
  return streak(await activeDays(db));
}

export async function stats(db) {
  const active = await activeDays(db);
  const sessionsTotal = await db.value('SELECT COUNT(*) FROM debriefs d JOIN conversations c ON c.id=d.conversation_id');
  const rows = (await db.all(
    `SELECT d.data, d.created_at, c.id cid, s.data sdata FROM debriefs d
     JOIN conversations c ON c.id=d.conversation_id JOIN scenarios s ON s.id=c.scenario_id
     ORDER BY d.created_at DESC, d.id DESC LIMIT ?`, [RECENT_SESSIONS],
  )).reverse();
  const sessions = rows.map(r => {
    const dd = JSON.parse(r.data);
    const sd = JSON.parse(r.sdata);
    return { conversation_id: r.cid, date: r.created_at.slice(0, 10), scores: dd.scores, category: sd.category, title: sd.title };
  });
  const errors = {};
  for (const r of await db.all(
    `SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0 AND created_at>=? GROUP BY error_type ORDER BY n DESC`,
    [addDays(today(), -30)],
  )) errors[r.error_type] = r.n;
  let words = 0;
  for (const r of await db.all("SELECT content FROM messages WHERE role='user'")) words += (r.content.match(/[A-Za-z']+/g) || []).length;
  const reviewed = await db.value('SELECT COUNT(*) FROM reviews');
  const speechByConversation = new Map();
  for (const row of await db.all(
    `SELECT conversation_id, COUNT(*) samples, AVG(wpm) avg_wpm, AVG(pauses) avg_pauses, AVG(fillers) avg_fillers
     FROM speech_attempts GROUP BY conversation_id`,
  )) speechByConversation.set(row.conversation_id, speechSummaryRow(row));
  for (const s of sessions) s.speech = speechByConversation.get(s.conversation_id) ?? emptySpeech();
  return {
    streak: streak(active), days: active.size, sessions, sessions_total: sessionsTotal, errors,
    words, reviewed, transfer: await transferStats(db),
    speech_by_conversation: [...speechByConversation].map(([cid, summary]) => ({ conversation_id: cid, ...summary })),
    weekly: await weeklyReport(db), error_trend: await errorTypeTrend(db), mastery: await masteryStats(db),
    review_retention: await reviewRetention(db), speech: await speechStats(db),
  };
}
