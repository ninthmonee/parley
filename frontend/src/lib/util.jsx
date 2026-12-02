import { Fragment, useSyncExternalStore } from 'react';

export const DIFF = { 1: '对手配合', 2: '对手较真', 3: '对手强势' };
export const DIFF_HINT = {
  1: '对方耐心配合，你卡住时会帮你接话。适合新场景先熟悉一遍。',
  2: '对方有自己的立场，会推回一两次，需要你说服。',
  3: '对方忙、怀疑、直接，会反复提出异议，只接受清楚又礼貌的理由。',
};
export const EX_TYPES = { translate: '中译英', fill: '填空', fix: '改错', transform: '句型转换', situation: '情境表达' };
export const SCORE_NAMES = { task: '任务完成', grammar: '语法准确', naturalness: '表达地道', tone: '语气得体' };

export const go = hash => { if (location.hash !== hash) location.hash = hash; };

export function longDate(iso) {
  const d = iso ? new Date(iso + 'T12:00:00') : new Date();
  return d.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' });
}
export function shortDate(iso) {
  if (!iso) return '';
  const d = new Date(iso.slice(0, 10) + 'T12:00:00');
  const today = new Date(); today.setHours(12, 0, 0, 0);
  const days = Math.round((today - d) / 86400000);
  if (days === 0) return '今天';
  if (days === 1) return '昨天';
  if (days === -1) return '明天';
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}
export const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'; };

export function fmtTokens(n) {
  n = Number(n) || 0;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1)}k`;
  return String(n);
}

export function fmtMoney(n, priced = true) {
  if (!priced || n == null) return '未定价';
  n = Number(n) || 0;
  if (n === 0) return '¥0';
  if (n < 0.01) return `¥${n.toFixed(4)}`;
  if (n < 1) return `¥${n.toFixed(3)}`;
  return `¥${n.toFixed(2)}`;
}

export function fmtUsage(tokens, chars) {
  const parts = [];
  if (tokens) parts.push(`${fmtTokens(tokens)} token`);
  if (chars) parts.push(`${fmtTokens(chars)} 字符`);
  return parts.join(' + ') || '0 token';
}

const tokens = s => String(s ?? '').match(/\s+|[\w'’-]+|[^\w\s]/g) || [];

/* Word-level diff rendered as <del>/<ins>. */
export function Diff({ from, to }) {
  const x = tokens(from), y = tokens(to), n = x.length, m = y.length;
  const dp = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    dp[i][j] = x[i].toLowerCase() === y[j].toLowerCase() ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out = [];
  let i = 0, j = 0, del = '', ins = '', k = 0;
  const flush = () => {
    if (del.trim()) out.push(<del key={k++}>{del.trim()}</del>, ' ');
    else if (del) out.push(del);
    if (ins.trim()) out.push(<ins key={k++}>{ins.trim()}</ins>, ' ');
    else if (ins) out.push(ins);
    del = ins = '';
  };
  while (i < n && j < m) {
    if (x[i].toLowerCase() === y[j].toLowerCase()) { flush(); out.push(y[j]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) del += x[i++];
    else ins += y[j++];
  }
  while (i < n) del += x[i++];
  while (j < m) ins += y[j++];
  flush();
  return <span className="diff">{out.map((p, idx) => (typeof p === 'string' ? <Fragment key={'t' + idx}>{p}</Fragment> : p))}</span>;
}

/* Renders "___" in exercise prompts as a visible blank. */
export function Blanks({ text }) {
  const parts = String(text || '').split(/_{2,}/);
  return parts.map((p, i) => <Fragment key={i}>{p}{i < parts.length - 1 && <span className="blank" aria-label="空格" />}</Fragment>);
}

export const cx = (...a) => a.filter(Boolean).join(' ');

/* shadcn-style alias */
export const cn = cx;

/* Reactively matches a CSS media query. */
export function useMedia(query) {
  return useSyncExternalStore(
    cb => { const m = window.matchMedia(query); m.addEventListener('change', cb); return () => m.removeEventListener('change', cb); },
    () => window.matchMedia(query).matches,
    () => false,
  );
}
export const useMobile = () => useMedia('(max-width: 760px)');
export const useReducedMotion = () => useMedia('(prefers-reduced-motion: reduce)');

/* A stable warm hue per character name, for avatars. */
export function nameHue(name = '') {
  let h = 0;
  for (const ch of String(name)) h = (h * 31 + ch.codePointAt(0)) % 360;
  return h;
}
export const initials = (name = '') => String(name).trim().split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase() || '?';
