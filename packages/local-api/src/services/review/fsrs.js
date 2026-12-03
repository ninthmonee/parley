/** FSRS v5 scheduling (mirror of services/review/fsrs.py). */
import { float, floatOr, int, intOr, round } from '../../core/py.js';
import { addDays, addSeconds, daysBetween, now, today, tryDateTime } from '../../core/time.js';
import { clamp } from './matching.js';

export const INTERVALS = [1, 3, 7, 14, 30, 60];
export const RATINGS = ['again', 'hard', 'good', 'easy'];
export const RATING_VALUE = { again: 1, hard: 2, good: 3, easy: 4 };
export const W = [
  0.40255, 1.18385, 3.173, 15.69105, 7.1949, 0.5345, 1.4604, 0.0046, 1.54575, 0.1192,
  1.01925, 1.9395, 0.11, 0.29605, 2.2698, 0.2315, 2.9898, 0.51655, 0.6621,
];
export const FSRS_DECAY = -0.5;
export const FSRS_FACTOR = 19 / 81;
export const AGAIN_MINUTES = 10;
export const MAX_INTERVAL = 36500;
export const MIN_STABILITY = 0.1;
export const LEECH_THRESHOLD = 8;

/** Naive timestamps are carried as 'YYYY-MM-DDTHH:MM:SS' strings. */
export function parseDt(value) {
  if (!value) return null;
  const t = String(value).trim();
  if (!tryDateTime(t)) return null;
  const m = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(t);
  return `${m[1]}T${m[2] ?? '00'}:${m[3] ?? '00'}:${m[4] ?? '00'}`;
}

export const nowDt = () => parseDt(now());

export const initialDifficulty = r => clamp(W[4] - Math.exp(W[5] * (r - 1)) + 1, 1.0, 10.0);

export function nextDifficulty(d, r) {
  d -= W[6] * (r - 3);
  return clamp(W[7] * initialDifficulty(4) + (1 - W[7]) * d, 1.0, 10.0);
}

export function retrievability(elapsed, stability) {
  if (stability <= 0) return 0.0;
  return (1 + FSRS_FACTOR * Math.max(0, elapsed) / stability) ** FSRS_DECAY;
}

export const shortTermStability = (s, r) => Math.max(MIN_STABILITY, s * Math.exp(W[17] * (r - 3 + W[18])));

export function nextStability(s, d, elapsed, r, state) {
  const learning = state === 'learning' || state === 'relearning';
  if (r === 1) {
    if (elapsed <= 0 && learning) return shortTermStability(s, r);
    const R = retrievability(elapsed, s);
    return Math.max(MIN_STABILITY, W[11] * d ** (-W[12]) * ((s + 1) ** W[13] - 1) * Math.exp(W[14] * (1 - R)));
  }
  if (elapsed <= 0 && learning) return shortTermStability(s, r);
  const R = retrievability(elapsed, s);
  const hard = r === 2 ? W[15] : 1.0;
  const easy = r === 4 ? W[16] : 1.0;
  return Math.max(MIN_STABILITY, s * (1 + Math.exp(W[8]) * (11 - d) * s ** (-W[9]) * (Math.exp(W[10] * (1 - R)) - 1) * hard * easy));
}

export function elapsedDays(item, reviewDt) {
  const last = parseDt(item.last_review);
  if (!last) return 0;
  return Math.max(0, daysBetween(reviewDt.slice(0, 10), last.slice(0, 10)));
}

export const nextState = (state, rating) => (rating === 'again' ? (['review', 'relearning'].includes(state) ? 'relearning' : 'learning') : 'review');

export function retentionFactor(target) {
  const t = clamp(floatOr(target, 0.9), 0.8, 0.97);
  const base = 0.9 ** (1 / FSRS_DECAY) - 1;
  return (t ** (1 / FSRS_DECAY) - 1) / base;
}

export function targetRetention(cfg = null) {
  try { return clamp(float((cfg || {}).fsrs_target_retention ?? 0.9), 0.8, 0.97); } catch { return 0.9; }
}

const num = (v, d) => floatOr(v || d, d);

export function fsrsNext(item, rating, reviewDt = null, target = 0.9) {
  reviewDt = reviewDt || nowDt();
  const r = RATING_VALUE[rating];
  const stateBefore = String(item.fsrs_state || 'new');
  const sBefore = num(item.stability, 0);
  const dBefore = num(item.difficulty, 5);
  const repsBefore = intOr(item.reps || 0, 0);
  const lapsesBefore = intOr(item.lapses || 0, 0);
  const elapsed = elapsedDays(item, reviewDt);
  let sAfter;
  let dAfter;
  if (stateBefore === 'new' || sBefore <= 0) {
    sAfter = W[r - 1];
    dAfter = initialDifficulty(r);
  } else {
    sAfter = nextStability(sBefore, dBefore, elapsed, r, stateBefore);
    dAfter = nextDifficulty(dBefore, r);
  }
  sAfter = Math.max(MIN_STABILITY, sAfter);
  dAfter = clamp(dAfter, 1.0, 10.0);
  const stateAfter = nextState(stateBefore, rating);
  let interval;
  let due;
  if (rating === 'again') {
    interval = 0;
    due = addSeconds(reviewDt, AGAIN_MINUTES * 60);
  } else {
    interval = clamp(int(round(sAfter * retentionFactor(target))), 1, MAX_INTERVAL);
    due = addDays(reviewDt.slice(0, 10), interval);
  }
  const lapsesAfter = lapsesBefore + (rating === 'again' && stateBefore === 'review' ? 1 : 0);
  return {
    rating,
    state_before: stateBefore,
    state: stateAfter,
    state_after: stateAfter,
    stability_before: round(sBefore, 6),
    stability: round(sAfter, 6),
    stability_after: round(sAfter, 6),
    difficulty_before: round(dBefore, 6),
    difficulty: round(dAfter, 6),
    difficulty_after: round(dAfter, 6),
    elapsed_days: elapsed,
    scheduled_days: interval,
    interval_days: interval,
    due,
    reps: repsBefore + 1,
    lapses: lapsesAfter,
  };
}

export function previewRatings(item, reviewDt = null, target = 0.9) {
  reviewDt = reviewDt || nowDt();
  return Object.fromEntries(RATINGS.map(rating => [rating, fsrsNext(item, rating, reviewDt, target)]));
}

export function fsrsInfo(item) {
  const state = String(item.fsrs_state || 'new');
  const stability = num(item.stability, 0);
  const elapsed = intOr(item.elapsed_days || 0, 0);
  const scheduled = intOr(item.scheduled_days || 0, 0);
  const currentElapsed = item.last_review ? elapsedDays(item, nowDt()) : elapsed;
  return {
    state,
    stability: round(stability, 6),
    difficulty: round(num(item.difficulty, 5), 6),
    reps: intOr(item.reps || 0, 0),
    lapses: intOr(item.lapses || 0, 0),
    last_review: item.last_review ?? null,
    elapsed_days: elapsed,
    scheduled_days: scheduled,
    interval_days: scheduled,
    due: item.due ?? null,
    retrievability: stability ? round(retrievability(currentElapsed, stability), 4) : 0.0,
  };
}

/** Legacy stage helper kept for existing callers. */
export function schedule(stage, res) {
  let newStage;
  let days;
  if (res === 'good' || res === 'easy') {
    newStage = Math.min(stage + 1, INTERVALS.length);
    days = INTERVALS[Math.min(stage, INTERVALS.length - 1)];
  } else if (res === 'hard') {
    newStage = Math.max(stage - 1, 0);
    days = 1;
  } else {
    newStage = 0;
    days = 1;
  }
  return [newStage, addDays(today(), days)];
}
