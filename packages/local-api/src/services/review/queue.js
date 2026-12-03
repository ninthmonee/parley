/** The review queue (mirror of services/review/queue.py). */
import { ApiError } from '../../core/errors.js';
import { int, round, sorted } from '../../core/py.js';
import { addDays, now, today } from '../../core/time.js';
import { itemRow } from '../catalog.js';
import { withTarget } from './cards.js';
import { LEECH_THRESHOLD, RATINGS, fsrsInfo, fsrsNext, nowDt, previewRatings, schedule, targetRetention } from './fsrs.js';

export async function reviewLimits(db, cfg = null) {
  cfg = cfg && typeof cfg === 'object' ? cfg : {};
  const limit = (key, fallback) => { try { return Math.max(0, Math.min(500, int(cfg[key] ?? fallback))); } catch { return fallback; } };
  const newLimit = limit('review_new_limit', 20);
  const reviewLimit = limit('review_daily_limit', 50);
  const start = today();
  const end = addDays(today(), 1);
  const row = await db.get(
    `SELECT
       SUM(CASE WHEN COALESCE(state_before,'new')='new' THEN 1 ELSE 0 END) new_done,
       SUM(CASE WHEN COALESCE(state_before,'new')<>'new' THEN 1 ELSE 0 END) review_done
     FROM reviews WHERE reviewed_at>=? AND reviewed_at<?`, [start, end],
  );
  const newDone = int(row.new_done || 0);
  const reviewDone = int(row.review_done || 0);
  const due = await db.get(
    `SELECT
       SUM(CASE WHEN reps=0 THEN 1 ELSE 0 END) new_due,
       SUM(CASE WHEN reps>0 THEN 1 ELSE 0 END) review_due
     FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?`, [now()],
  );
  return {
    new_limit: newLimit,
    review_limit: reviewLimit,
    new_done_today: newDone,
    review_done_today: reviewDone,
    new_remaining: newLimit ? Math.max(0, newLimit - newDone) : null,
    review_remaining: reviewLimit ? Math.max(0, reviewLimit - reviewDone) : null,
    new_due: int(due.new_due || 0),
    review_due: int(due.review_due || 0),
  };
}

export async function dueItems(db, limit = 30, entryType = null, newLimit = null, reviewLimit = null, target = 0.9) {
  let sql = 'SELECT * FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?';
  const params = [now()];
  if (entryType === 'word' || entryType === 'sentence') {
    sql += ' AND entry_type=?';
    params.push(entryType);
  }
  sql += ' ORDER BY due, id LIMIT ?';
  const limited = newLimit !== null || reviewLimit !== null;
  params.push(limited ? Math.max(int(limit), 1000) : int(limit));
  let rows = (await db.all(sql, params)).map(itemRow);
  if (limited) {
    let fresh = rows.filter(item => int(item.reps || 0) === 0);
    let review = rows.filter(item => int(item.reps || 0) > 0);
    if (newLimit !== null) fresh = fresh.slice(0, Math.max(0, int(newLimit)));
    if (reviewLimit !== null) review = review.slice(0, Math.max(0, int(reviewLimit)));
    rows = sorted([...fresh, ...review], item => [item.due || '', item.id || 0]).slice(0, int(limit));
  }
  return rows.map(item => withTarget(item, target));
}

const pct = v => round(v * 100);

export async function calibration(db, currentTarget = 0.9, days = 90) {
  const since = addDays(today(), -days);
  const rows = await db.all(
    `SELECT result FROM reviews
     WHERE reviewed_at>=? AND COALESCE(state_before,'new')<>'new'
     ORDER BY reviewed_at DESC LIMIT 500`, [since],
  );
  const samples = rows.length;
  const retained = rows.filter(r => ['hard', 'good', 'easy'].includes(r.result)).length;
  const observed = samples ? round(retained / samples, 3) : 0.0;
  const current = targetRetention({ fsrs_target_retention: currentTarget });
  let suggested = current;
  let note = `还需要更多复习记录才能校准，目前保持 ${pct(current)}% 目标保留率。`;
  if (samples >= 10) {
    if (observed < 0.8) {
      suggested = Math.min(0.95, round(current + 0.02, 2));
      note = `最近复习保留率约 ${pct(observed)}%，偏低，建议把目标提高到 ${pct(suggested)}%。`;
    } else if (observed > 0.95) {
      suggested = Math.max(0.8, round(current - 0.02, 2));
      note = `最近复习保留率约 ${pct(observed)}%，偏高，可以把目标降到 ${pct(suggested)}% 以减少复习量。`;
    } else {
      note = `最近复习保留率约 ${pct(observed)}%，当前 ${pct(current)}% 目标合适。`;
    }
  }
  return { samples, observed_rate: observed, current_target: current, suggested_target: suggested, note_zh: note };
}

export async function rateItem(db, itemId, res, target = 0.9) {
  if (!RATINGS.includes(res)) throw new ApiError('result 必须是 again / hard / good / easy');
  const row = await db.get('SELECT * FROM items WHERE id=? AND deleted=0', [itemId]);
  if (!row) throw new ApiError('条目不存在', 404);
  const reviewDt = nowDt();
  const reviewedAt = reviewDt;
  const item = { ...row };
  const t = fsrsNext(item, res, reviewDt, target);
  const [stage] = schedule(int(row.stage || 0), res);
  const leech = t.lapses >= LEECH_THRESHOLD && res === 'again';
  await db.run(
    `UPDATE items SET stage=?, due=?, stability=?, difficulty=?, reps=?, lapses=?,
     fsrs_state=?, last_review=?, elapsed_days=?, scheduled_days=?, suspended=? WHERE id=?`,
    [stage, t.due, t.stability, t.difficulty, t.reps, t.lapses, t.state, reviewedAt,
      t.elapsed_days, t.scheduled_days, leech ? 1 : row.suspended, row.id],
  );
  await db.run(
    `INSERT INTO reviews(item_id, result, reviewed_at, next_due, elapsed_days,
     scheduled_days, stability_before, stability_after, difficulty_before,
     difficulty_after, state_before, state_after) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`,
    [row.id, res, reviewedAt, t.due, t.elapsed_days, t.scheduled_days, t.stability_before,
      t.stability, t.difficulty_before, t.difficulty, t.state_before, t.state],
  );
  const updated = { ...(await db.get('SELECT * FROM items WHERE id=?', [row.id])) };
  const preview = previewRatings(updated, reviewDt, target);
  const info = fsrsInfo(updated);
  info.preview = preview;
  return {
    id: row.id, result: res, stage, due: t.due, interval_days: t.interval_days,
    state: t.state, fsrs_state: t.state, stability: t.stability, difficulty: t.difficulty,
    reps: t.reps, lapses: t.lapses, suspended: Boolean(leech || row.suspended),
    elapsed_days: t.elapsed_days, scheduled_days: t.scheduled_days, fsrs: info, preview,
  };
}
