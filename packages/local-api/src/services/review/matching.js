/** Deterministic answer comparison (mirror of services/review/matching.py). */
import { canonicalTokens } from '../../content/synonyms.js';
import { sequenceRatio } from '../../core/difflib.js';
import { compare, round } from '../../core/py.js';

export const STOPWORDS = new Set([
  'a', 'an', 'the', 'to', 'of', 'in', 'on', 'at', 'for', 'from', 'and', 'or',
  'but', 'is', 'are', 'was', 'were', 'be', 'been', 'being', 'am',
]);
export const ARTICLES = new Set(['a', 'an', 'the']);

export const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
export const text = value => (typeof value === 'string' ? value.trim() : '');

export function expandContractions(t) {
  return t
    .replace(/\bwon't\b/g, 'will not')
    .replace(/\bcan't\b/g, 'cannot')
    .replace(/\bshan't\b/g, 'shall not')
    .replace(/n't\b/g, ' not')
    .replace(/'re\b/g, ' are')
    .replace(/'ve\b/g, ' have')
    .replace(/'ll\b/g, ' will')
    .replace(/'d\b/g, ' would')
    .replace(/'m\b/g, ' am');
}

export const SPOKEN_VARIANTS = {
  cannot: 'can not', gonna: 'going to', wanna: 'want to', gotta: 'got to', kinda: 'kind of',
  sorta: 'sort of', outta: 'out of', lemme: 'let me', gimme: 'give me', dunno: 'do not know',
  okay: 'ok', towards: 'toward', whilst: 'while', amongst: 'among', learnt: 'learned', spelt: 'spelled',
};
const VARIANT_RE = new RegExp(`\\b(?:${Object.keys(SPOKEN_VARIANTS).join('|')})\\b`, 'g');

export const expandVariants = t => t.replace(VARIANT_RE, m => SPOKEN_VARIANTS[m]);

/** Python str.lower() differs from toLowerCase() only for a few non-ASCII letters, which are stripped next anyway. */
export function normalizeText(value) {
  let t = String(value ?? '').normalize('NFKC');
  t = t.replaceAll('’', "'").replaceAll('‘', "'").replaceAll('`', "'");
  t = t.toLowerCase();
  t = t.replace(/[^a-z0-9']+/g, ' ');
  t = t.replace(/\s+/g, ' ').trim();
  return expandVariants(expandContractions(t));
}

export const tokens = value => normalizeText(value).match(/[a-z0-9]+(?:'[a-z]+)?/g) || [];

export function levenshtein(aText, bText) {
  if (aText === bText) return 0;
  const a = Array.from(aText);
  const b = Array.from(bText);
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let previous = Array.from({ length: b.length + 1 }, (_, i) => i);
  a.forEach((ca, i) => {
    const current = [i + 1];
    b.forEach((cb, j) => {
      current.push(Math.min(previous[j + 1] + 1, current[j] + 1, previous[j] + (ca !== cb ? 1 : 0)));
    });
    previous = current;
  });
  return previous[previous.length - 1];
}

function counter(list) {
  const out = new Map();
  for (const t of list) out.set(t, (out.get(t) || 0) + 1);
  return out;
}

function subtractElements(a, b) {
  const ca = counter(a);
  const cb = counter(b);
  const out = [];
  for (const [k, n] of ca) {
    const left = n - (cb.get(k) || 0);
    for (let i = 0; i < left; i += 1) out.push(k);
  }
  return out;
}

export function multisetDiff(reference, answer) {
  const answerCounts = counter(answer);
  const matchedCounts = new Map();
  for (const [k, n] of counter(reference)) {
    const m = Math.min(n, answerCounts.get(k) || 0);
    if (m > 0) matchedCounts.set(k, m);
  }
  const matched = [];
  for (const t of reference) {
    if ((matchedCounts.get(t) || 0) > 0) {
      matched.push(t);
      matchedCounts.set(t, matchedCounts.get(t) - 1);
    }
  }
  return [matched, subtractElements(reference, answer), subtractElements(answer, reference)];
}

export function result(verdict, feedback, better, matched, missing, extra, score) {
  return { verdict, feedback_zh: feedback, better, matched, missing, extra, score };
}

export function wordResult(answer, reference) {
  const answerNorm = normalizeText(answer);
  const referenceNorm = normalizeText(reference);
  const answerTokens = tokens(answer);
  const referenceTokens = tokens(reference);
  if (!answerNorm) return result('wrong', '还没有作答。', reference, [], referenceTokens, [], 0.0);
  if (!referenceNorm) return result('wrong', '这条内容缺少参考答案。', reference, [], [], [], 0.0);
  if (answerNorm === referenceNorm) return result('correct', '词形正确。', reference, referenceTokens, [], [], 1.0);
  const distance = levenshtein(answerNorm, referenceNorm);
  const ratio = sequenceRatio(referenceNorm, answerNorm);
  let [matched, missing, extra] = multisetDiff(referenceTokens, answerTokens);
  if (!matched.length) [matched, missing, extra] = [[], [referenceNorm], [answerNorm]];
  const refLen = Array.from(referenceNorm).length;
  if (distance <= 1 && (refLen >= 4 || ratio >= 0.6)) {
    return result('close', '词形很接近，注意拼写。', reference, matched, missing, extra, round(Math.max(0.68, ratio * 0.9), 3));
  }
  if (distance <= 2 && ratio >= 0.7) {
    return result('close', '词形接近，但还有字母不同。', reference, matched, missing, extra, round(Math.max(0.55, ratio * 0.85), 3));
  }
  return result('wrong', `词形不匹配，参考答案是 ${reference}。`, reference, matched, missing, extra, round(Math.min(0.45, ratio * 0.5), 3));
}

const sameList = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

export function sentenceResult(answer, reference) {
  const answerNorm = normalizeText(answer);
  const referenceNorm = normalizeText(reference);
  const answerTokens = tokens(answer);
  const referenceTokens = tokens(reference);
  if (!answerNorm) return result('wrong', '还没有作答。', reference, [], referenceTokens, [], 0.0);
  if (!referenceNorm) return result('wrong', '这条内容缺少参考答案。', reference, [], [], [], 0.0);
  if (answerNorm === referenceNorm || sameList(answerTokens, referenceTokens)) {
    return result('correct', '和参考答案一致，表达正确。', reference, referenceTokens, [], [], 1.0);
  }
  const canonicalRef = canonicalTokens(referenceTokens);
  const canonicalAnswer = canonicalTokens(answerTokens);
  if (canonicalRef.length && sameList(canonicalRef, canonicalAnswer)) {
    return result('correct', '同义表达，意思和句子功能都对。', reference, referenceTokens, [], [], 1.0);
  }
  const [matched, missing, extra] = multisetDiff(referenceTokens, answerTokens);
  const [canonicalMatched] = multisetDiff(canonicalRef, canonicalAnswer);
  const coverage = matched.length / Math.max(1, referenceTokens.length);
  const canonicalCoverage = canonicalMatched.length / Math.max(1, canonicalRef.length);
  const sequence = sequenceRatio(referenceTokens, answerTokens);
  const charRatio = sequenceRatio(referenceNorm, answerNorm);
  const contentRef = referenceTokens.filter(t => !STOPWORDS.has(t));
  const contentAnswer = answerTokens.filter(t => !STOPWORDS.has(t));
  const [contentMatched] = multisetDiff(contentRef, contentAnswer);
  const contentCoverage = contentMatched.length / Math.max(1, contentRef.length);
  const significantMissing = missing.filter(t => !ARTICLES.has(t));
  const significantExtra = extra.filter(t => !ARTICLES.has(t));
  const score = round(0.4 * contentCoverage + 0.2 * coverage + 0.2 * canonicalCoverage + 0.1 * sequence + 0.1 * charRatio, 3);
  if (score >= 0.88 && !significantMissing.length && !significantExtra.length) {
    return result('correct', '意思和句子结构都对。', reference, matched, missing, extra, score);
  }
  if (score >= 0.62) {
    let feedback = '很接近了';
    if (missing.length) feedback += '，还缺少：' + missing.slice(0, 6).join(', ');
    if (extra.length) feedback += '；多了：' + extra.slice(0, 6).join(', ');
    return result('close', feedback + '。', reference, matched, missing, extra, score);
  }
  return result('wrong', '和参考答案差距较大，再试一次。', reference, matched, missing, extra, score);
}

const RANK = { correct: 3, close: 2, wrong: 1 };

export function bestOf(candidates, fallback) {
  let best = null;
  for (const candidate of candidates) {
    if (best === null || compare([RANK[candidate.verdict], candidate.score], [RANK[best.verdict], best.score]) > 0) best = candidate;
  }
  return best || fallback;
}

export function bestSentenceResult(answer, references) {
  return bestOf(references.map(r => sentenceResult(answer, r)), result('wrong', '这条内容缺少参考答案。', '', [], [], [], 0.0));
}

export function looksLikeWord(value) {
  const t = text(value);
  if (!t || /[.!?,;:]/.test(t)) return false;
  const core = t.trim();
  if (core.split(/\s+/).filter(Boolean).length !== 1) return false;
  return /^[A-Za-z0-9][A-Za-z0-9'’\-]{0,59}$/.test(core);
}
