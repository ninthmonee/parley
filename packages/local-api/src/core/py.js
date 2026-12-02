/**
 * Python semantics the port relies on, in one place.
 *
 * The services were written in Python; translating them line by line is only
 * correct where JavaScript behaves the same. These helpers cover the cases
 * where it does not: truthiness ([] and {} are false in Python), int()/float()
 * parsing, banker's rounding, slicing by code point, and tuple ordering.
 */

/** Python truthiness: '', 0, NaN, null, undefined, [], {} are false. */
export function truthy(value) {
  if (value === null || value === undefined) return false;
  if (typeof value === 'number') return value !== 0 && !Number.isNaN(value);
  if (typeof value === 'string') return value.length > 0;
  if (typeof value === 'boolean') return value;
  if (Array.isArray(value)) return value.length > 0;
  if (value instanceof Map || value instanceof Set) return value.size > 0;
  if (typeof value === 'object') return Object.keys(value).length > 0;
  return Boolean(value);
}

/** `a or b` */
export const or = (a, b) => (truthy(a) ? a : b);

export class PyValueError extends Error {}

/** Python int(): bools, finite numbers (truncated) and integer strings; else throws. */
export function int(value) {
  if (typeof value === 'boolean') return value ? 1 : 0;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new PyValueError(`int(${value})`);
    return Math.trunc(value);
  }
  if (typeof value === 'string') {
    const text = value.trim().replace(/_/g, '');
    if (/^[+-]?\d+$/.test(text)) return parseInt(text, 10);
  }
  throw new PyValueError(`invalid int: ${String(value)}`);
}

/** Python float(): numbers, bools and numeric strings (incl. inf/nan); else throws. */
export function float(value) {
  if (typeof value === 'boolean') return value ? 1 : 0;
  if (typeof value === 'number') return value;
  if (typeof value === 'string') {
    const text = value.trim().toLowerCase();
    if (/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/.test(text)) return Number(text);
    if (/^[+-]?(inf|infinity)$/.test(text)) return text.startsWith('-') ? -Infinity : Infinity;
    if (/^[+-]?nan$/.test(text)) return NaN;
  }
  throw new PyValueError(`invalid float: ${String(value)}`);
}

/** int()/float() with a fallback instead of an exception. */
export function intOr(value, fallback) {
  try { return int(value); } catch { return fallback; }
}
export function floatOr(value, fallback) {
  try { return float(value); } catch { return fallback; }
}

/** Python round(): half to even on the exact binary value, e.g. round(2.675, 2) === 2.67. */
export function round(value, ndigits = 0) {
  if (!Number.isFinite(value)) return value;
  const negative = value < 0;
  // toFixed(20) gives the exact decimal digits of the double, so ties are only real ties.
  const [whole, frac = ''] = Math.abs(value).toFixed(20).split('.');
  const keep = frac.slice(0, ndigits);
  const rest = frac.slice(ndigits);
  let digits = BigInt(whole + keep);
  const first = Number(rest[0] || '0');
  const tail = rest.slice(1).replace(/0+$/, '');
  if (first > 5 || (first === 5 && (tail || digits % 2n === 1n))) digits += 1n;
  let out = Number(digits) / 10 ** ndigits;
  if (ndigits > 0) out = Number(out.toFixed(ndigits));
  return negative ? -out : out;
}

/** s[:n] by code point (Python slices strings by code point, JS by UTF-16 unit). */
export function slice(text, start, end) {
  const chars = Array.from(String(text ?? ''));
  return chars.slice(start, end).join('');
}

/** len(s) by code point. */
export const len = text => Array.from(String(text ?? '')).length;

/** Python str() of a value the way the services use it (None -> 'None' is never wanted, so ''). */
export function str(value) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'True' : 'False';
  return String(value);
}

/** Compare like Python tuples/values: numbers numerically, strings by code point, arrays element-wise. */
export function compare(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) {
    const n = Math.min(a.length, b.length);
    for (let i = 0; i < n; i += 1) {
      const c = compare(a[i], b[i]);
      if (c) return c;
    }
    return a.length - b.length;
  }
  if (typeof a === 'boolean') a = a ? 1 : 0;
  if (typeof b === 'boolean') b = b ? 1 : 0;
  if (a === b) return 0;
  if (a === null || a === undefined) return -1;
  if (b === null || b === undefined) return 1;
  return a < b ? -1 : 1;
}

/** sorted(items, key=key, reverse=reverse) — stable like Python. */
export function sorted(items, key = x => x, reverse = false) {
  const decorated = Array.from(items, (item, index) => [key(item), index, item]);
  decorated.sort((x, y) => (reverse ? compare(y[0], x[0]) : compare(x[0], y[0])) || x[1] - y[1]);
  return decorated.map(entry => entry[2]);
}

export const isDict = value => value !== null && typeof value === 'object' && !Array.isArray(value);

/** dict.get with Python's "missing or None" -> default semantics only for missing keys. */
export function get(obj, key, fallback = undefined) {
  return isDict(obj) && Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : fallback;
}

/** max()/min() over numbers with a default for empty input. */
export function max(values, fallback = undefined) {
  const list = Array.from(values);
  if (!list.length) return fallback;
  return list.reduce((a, b) => (compare(b, a) > 0 ? b : a));
}
export function min(values, fallback = undefined) {
  const list = Array.from(values);
  if (!list.length) return fallback;
  return list.reduce((a, b) => (compare(b, a) < 0 ? b : a));
}

export const sum = values => Array.from(values).reduce((a, b) => a + b, 0);

/** JSON text for the database (any valid JSON reads back the same in both apps). */
export const dumps = value => JSON.stringify(value);

/** Deep copy of plain JSON data. */
export const clone = value => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

/** json.dumps(value, ensure_ascii=False) exactly as Python prints it (', ' and ': ' separators). */
export function pyJson(value) {
  if (Array.isArray(value)) return '[' + value.map(pyJson).join(', ') + ']';
  if (isDict(value)) {
    return '{' + Object.entries(value).map(([k, v]) => `${JSON.stringify(k)}: ${pyJson(v)}`).join(', ') + '}';
  }
  if (value === undefined) return 'null';
  if (typeof value === 'number' && Number.isInteger(value) === false && Number.isFinite(value)) return String(value);
  return JSON.stringify(value);
}

/** Python str.split() with no arguments. */
export const words = text => String(text ?? '').trim().split(/\s+/).filter(Boolean);
