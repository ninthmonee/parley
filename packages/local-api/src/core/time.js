/**
 * Dates as the Python services use them: local calendar dates ('YYYY-MM-DD')
 * and naive local timestamps ('YYYY-MM-DDTHH:MM:SS', isoformat(timespec='seconds')).
 * The clock can be replaced in tests (setClock).
 */

let clock = () => new Date();

export function setClock(fn) { clock = fn || (() => new Date()); }
export const nowDate = () => clock();

const pad = n => String(n).padStart(2, '0');

export function isoDate(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function isoDateTime(d) {
  return `${isoDate(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** date.today().isoformat() */
export const today = () => isoDate(clock());

/** datetime.now().isoformat(timespec='seconds') */
export const now = () => isoDateTime(clock());

/** Parse 'YYYY-MM-DD' (or a longer ISO string) as a local date at midnight. */
export function parseDate(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ''));
  if (!m) throw new RangeError(`invalid date: ${value}`);
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (d.getMonth() !== Number(m[2]) - 1) throw new RangeError(`invalid date: ${value}`);
  return d;
}

/** Parse 'YYYY-MM-DDTHH:MM[:SS[.fff]]' as local time; date-only strings give midnight. */
export function parseDateTime(value) {
  const text = String(value || '');
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?/.exec(text);
  if (!m) throw new RangeError(`invalid datetime: ${value}`);
  const ms = m[7] ? Number((m[7] + '000').slice(0, 3)) : 0;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]),
    Number(m[4] || 0), Number(m[5] || 0), Number(m[6] || 0), ms);
}

/** date + timedelta(days=n) on ISO dates. */
export function addDays(day, n) {
  const d = parseDate(day);
  d.setDate(d.getDate() + n);
  return isoDate(d);
}

/** (a - b).days for ISO dates. */
export function daysBetween(a, b) {
  const ms = parseDate(a) - parseDate(b);
  return Math.round(ms / 86400000);
}

export const weekday = day => (parseDate(day).getDay() + 6) % 7; // Monday = 0 like Python

/** Naive datetime + timedelta(seconds=n): wall-clock arithmetic, no DST shifts (like Python). */
export function addSeconds(dateTime, seconds) {
  const d = parseDateTime(dateTime);
  const utc = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()) + seconds * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${utc.getUTCFullYear()}-${p(utc.getUTCMonth() + 1)}-${p(utc.getUTCDate())}T${p(utc.getUTCHours())}:${p(utc.getUTCMinutes())}:${p(utc.getUTCSeconds())}`;
}

/** (b - a).total_seconds() for naive local timestamps, wall-clock (no DST shifts). */
export function secondsBetween(a, b) {
  const wall = v => { const d = parseDateTime(v); return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()); };
  return (wall(b) - wall(a)) / 1000;
}

/** Python datetime.fromisoformat for the shapes the app stores; null when invalid. */
export function tryDateTime(value) {
  if (!value) return null;
  const text = String(value).trim();
  if (!/^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?(?:Z|[+-]\d{2}:?\d{2})?$/.test(text)) return null;
  try { return parseDateTime(text); } catch { return null; }
}

/** First day of the month of an ISO date. */
export const monthStart = day => day.slice(0, 8) + '01';
