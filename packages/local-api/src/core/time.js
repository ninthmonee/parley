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

export function addSeconds(dateTime, seconds) {
  const d = parseDateTime(dateTime);
  d.setTime(d.getTime() + seconds * 1000);
  return isoDateTime(d);
}
