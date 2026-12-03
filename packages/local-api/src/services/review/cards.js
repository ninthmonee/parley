/** What a review card asks (mirror of services/review/cards.py). */
import { sequenceRatio } from '../../core/difflib.js';
import { compare, intOr, isDict, max, round } from '../../core/py.js';
import { PyRandom } from '../../core/pyrandom.js';
import { today } from '../../core/time.js';
import { fsrsInfo, previewRatings } from './fsrs.js';
import { STOPWORDS, levenshtein, looksLikeWord, normalizeText, result, text, tokens } from './matching.js';

const dataOf = item => (isDict(item.data) ? item.data : {});
const escapeRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const words = s => s.split(/\s+/).filter(Boolean);

export function primaryText(data, entryType = 'sentence') {
  if (!isDict(data)) return '';
  const keys = entryType === 'word'
    ? ['headword', 'word', 'en', 'term', 'answer', 'corrected', 'text', 'original']
    : ['corrected', 'answer', 'en', 'text', 'original', 'word'];
  for (const key of keys) {
    const v = text(data[key]);
    if (v) return v;
  }
  if (isDict(data.practice)) {
    for (const key of ['answer', 'corrected', 'en', 'word']) {
      const v = text(data.practice[key]);
      if (v) return v;
    }
  }
  return '';
}

export function inferEntryType(data, explicit = null) {
  if (explicit === 'word' || explicit === 'sentence') return explicit;
  if (!isDict(data)) return 'sentence';
  if (data.entry_type === 'word' || data.entry_type === 'sentence') return data.entry_type;
  for (const key of ['word', 'headword', 'term']) {
    const v = text(data[key]);
    if (v && words(normalizeText(v)).length <= 4) return 'word';
  }
  return looksLikeWord(primaryText(data, 'sentence')) ? 'word' : 'sentence';
}

export const wordForm = data => primaryText(data, 'word');

export function meaningZh(data) {
  if (!isDict(data)) return '';
  for (const key of ['meaning_zh', 'zh', 'meaning', 'definition_zh', 'definition', 'prompt_zh', 'example_zh', 'usage_zh', 'explanation_zh']) {
    const v = text(data[key]);
    if (v) return v;
  }
  return '';
}

export function meaningNorm(value) {
  return String(value ?? '').normalize('NFKC').toLowerCase().replace(/[^0-9a-z一-鿿]+/g, '');
}

export function meaningValues(data) {
  const values = [];
  const primary = meaningZh(data);
  if (primary) {
    values.push(primary);
    values.push(...primary.split(/[；;、,，/|]+/));
  }
  const practice = isDict(data) ? data.practice : null;
  if (isDict(practice)) {
    for (const key of ['prompt_zh', 'meaning_zh']) {
      const v = text(practice[key]);
      if (v) values.push(v);
    }
  }
  const seen = new Set();
  const out = [];
  for (let value of values) {
    value = text(value);
    const key = meaningNorm(value) || value;
    if (key && !seen.has(key)) {
      seen.add(key);
      out.push(value);
    }
  }
  return out;
}

export function wordExample(data) {
  if (!isDict(data)) return '';
  for (const key of ['example', 'example_en', 'context', 'sentence']) {
    const v = text(data[key]);
    if (v) return v;
  }
  return '';
}

/** [sentence with the headword blanked, target word]. */
export function wordFill(data) {
  const headword = wordForm(data);
  const example = wordExample(data);
  if (!headword || !example) return ['', ''];
  const pattern = new RegExp(`(?<![A-Za-z])${escapeRe(headword)}(?![A-Za-z])`, 'i');
  if (!pattern.test(example)) return ['', ''];
  return [example.replace(pattern, '_____'), headword];
}

export function wordMode(item) {
  const data = dataOf(item);
  const reps = Math.max(0, intOr(item.reps || 0, 0));
  if (reps <= 0) return 'produce';
  if (reps === 1) return 'recognize';
  if (reps === 2 && wordFill(data)[1]) return 'fill';
  if (reps >= 4 && wordExample(data)) return 'use';
  return 'produce';
}

const joinDot = values => values.filter(Boolean).join(' · ');

export function wordMeta(item) {
  const data = dataOf(item);
  const headword = wordForm(data);
  const meaning = meaningZh(data);
  const pos = text(data.pos);
  const ipa = text(data.ipa);
  const mode = wordMode(item);
  if (mode === 'recognize' && meaning) {
    return {
      mode: 'recognize', ask: '看英文，回忆中文意思：', prompt: headword, reference: meaning,
      hint_zh: joinDot([ipa, pos]), placeholder: '写下中文意思…', speak: headword,
    };
  }
  if (mode === 'fill') {
    const [prompt, target] = wordFill(data);
    if (prompt && target) {
      return {
        mode: 'fill', ask: '补全例句里遮住的词：', prompt, reference: target,
        hint_zh: text(data.example_zh) || meaning, placeholder: '补上遮住的词…', speak: target,
      };
    }
  }
  if (mode === 'use' && headword) {
    const example = wordExample(data);
    return {
      mode: 'use', ask: '用这个词造一个英文句子：', prompt: joinDot([headword, meaning]),
      reference: example || headword, hint_zh: '本地只检查目标词和句子长度，不判断整句语法。',
      placeholder: '用这个词写一个英文句子…', speak: example || headword,
    };
  }
  return {
    mode: 'produce', ask: '看中文释义，回忆英文词形：',
    prompt: meaning || text(data.example_zh) || text(data.context) || '生词',
    reference: headword, hint_zh: joinDot([ipa, pos, text(data.usage_zh)]),
    placeholder: '写下对应的英文生词…', speak: headword,
  };
}

export function meaningResult(answer, reference) {
  const a = meaningNorm(answer);
  const r = meaningNorm(reference);
  if (!a) return result('wrong', '还没有作答。', reference, [], [], [], 0.0);
  if (!r) return result('wrong', '这条生词缺少中文释义。', reference, [], [], [], 0.0);
  if (a === r || (Array.from(a).length >= 2 && r.includes(a))) return result('correct', '中文意思正确。', reference, [reference], [], [], 1.0);
  const ratio = sequenceRatio(r, a);
  if (ratio >= 0.72) return result('close', '意思接近，再精确一点。', reference, [], [], [], round(ratio, 3));
  return result('wrong', `参考意思是：${reference}`, reference, [], [], [], round(ratio * 0.5, 3));
}

const RANK = { correct: 3, close: 2, wrong: 1 };
export function bestMeaningResult(answer, references) {
  let best = null;
  for (const reference of references) {
    const c = meaningResult(answer, reference);
    if (best === null || compare([RANK[c.verdict], c.score], [RANK[best.verdict], best.score]) > 0) best = c;
  }
  return best || result('wrong', '这条生词缺少中文释义。', '', [], [], [], 0.0);
}

export function wordUseResult(answer, item) {
  const data = dataOf(item);
  const headword = wordForm(data);
  const toks = tokens(answer);
  const target = tokens(headword);
  const better = wordExample(data) || headword;
  if (!toks.length) return result('wrong', '还没有作答。', better, [], [headword], [], 0.0);
  let used = false;
  if (target.length) {
    for (let i = 0; i < Math.max(1, toks.length - target.length + 1); i += 1) {
      const window = toks.slice(i, i + target.length);
      if (window.length === target.length && window.every((t, k) => t === target[k])) { used = true; break; }
    }
  }
  if (!used) return result('wrong', `句子里还没有用上 ${headword}。`, better, [], [headword], toks, 0.2);
  if (toks.length < 4) return result('close', '目标词用上了，但句子太短，再扩展一点。', better, [headword], [], toks.slice(1), 0.7);
  return result('correct', '目标词已经用进完整句子；本地不判断整句语法。', better, [headword], [], [], 0.9);
}

export function translationPrompt(data) {
  if (!isDict(data)) return '';
  if (isDict(data.practice)) {
    const v = text(data.practice.prompt_zh);
    if (v) return v;
  }
  for (const key of ['zh', 'prompt_zh', 'meaning_zh']) {
    const v = text(data[key]);
    if (v) return v;
  }
  return '';
}

export function situationPrompt(data) {
  if (!isDict(data)) return '';
  const keys = ['situation_zh', 'scenario_zh', 'prompt_scene_zh'];
  if (isDict(data.practice)) {
    for (const key of keys) {
      const v = text(data.practice[key]);
      if (v) return v;
    }
  }
  for (const key of keys) {
    const v = text(data[key]);
    if (v) return v;
  }
  return '';
}

export function sentenceReference(item, mode) {
  const data = dataOf(item);
  if (item.kind === 'mistake') {
    if (mode === 'fix') return text(data.corrected) || primaryText(data, 'sentence');
    if (isDict(data.practice)) {
      const v = text(data.practice.answer) || text(data.practice.corrected);
      if (v) return v;
    }
    return text(data.corrected) || primaryText(data, 'sentence');
  }
  return text(data.en) || primaryText(data, 'sentence');
}

function pushValues(values, value) {
  if (typeof value === 'string') values.push(value);
  else if (Array.isArray(value)) values.push(...value);
}

export function acceptedValues(data, includePractice = true) {
  if (!isDict(data)) return [];
  const values = [];
  if (includePractice && isDict(data.practice)) {
    for (const key of ['answers', 'accepted', 'alternatives']) pushValues(values, data.practice[key]);
  }
  for (const key of ['answers', 'accepted', 'accepted_answers', 'alternatives']) pushValues(values, data[key]);
  return values.filter(v => text(v)).map(v => text(v));
}

export function sentenceAnswers(item, mode) {
  const references = [sentenceReference(item, mode), ...acceptedValues(dataOf(item), mode !== 'fix')];
  const seen = new Set();
  const out = [];
  for (const value of references) {
    const key = normalizeText(value);
    if (key && !seen.has(key)) {
      seen.add(key);
      out.push(value);
    }
  }
  return out;
}

export function mistakePhase(item) {
  const data = dataOf(item);
  const stage = Math.max(0, intOr(item.stage || 0, 0));
  const original = text(data.original);
  if (stage <= 0) return original ? 'fix' : (translationPrompt(data) ? 'translate' : 'cloze');
  if (stage === 1) return translationPrompt(data) ? 'translate' : 'cloze';
  const candidates = ['cloze'];
  if (situationPrompt(data)) candidates.push('situation');
  if (translationPrompt(data) || situationPrompt(data)) candidates.push('speak');
  if (candidates.length === 1) return candidates[0];
  const id = item.id === undefined || item.id === null ? 'None' : item.id;
  return new PyRandom(`${id}:${stage}:${today()}`).choice(candidates);
}

export function sentencePrompt(item, mode) {
  const data = dataOf(item);
  if (item.kind === 'mistake') {
    if (mode === 'fix') return text(data.original);
    if (mode === 'translate') return translationPrompt(data) || cloze(sentenceReference(item, 'fix'))[0];
    if (mode === 'situation') return situationPrompt(data) || translationPrompt(data);
    if (mode === 'speak') return situationPrompt(data) || translationPrompt(data) || text(data.example);
    if (mode === 'cloze') return cloze(sentenceReference(item, 'fix'))[0];
  }
  return text(data.zh) || meaningZh(data);
}

/** Hide one substantial word in a sentence. */
export function cloze(reference) {
  const toks = tokens(reference);
  const candidates = toks.filter(t => !STOPWORDS.has(t) && t.length >= 3);
  if (!candidates.length) return [reference, ''];
  const target = max(candidates.map(t => [[t.length, -toks.indexOf(t)], t]), undefined)[1];
  const re = new RegExp(`(?<![\\p{L}\\p{N}_])${escapeRe(target)}(?![\\p{L}\\p{N}_])`, 'iu');
  return [reference.replace(re, '_____'), target];
}

export function clozeResult(answer, reference, target) {
  const a = normalizeText(answer);
  const t = normalizeText(target);
  if (!a) return result('wrong', '还没有作答。', reference, [], [target], [], 0.0);
  if (!t || tokens(answer).includes(t) || a === normalizeText(reference)) return result('correct', '补全正确。', reference, [target], [], [], 1.0);
  if (levenshtein(a, t) <= 1 && Array.from(t).length >= 4) return result('close', '拼写很接近，注意缺失的字母。', reference, [], [target], [a], 0.75);
  if (sequenceRatio(a, normalizeText(reference)) >= 0.88) return result('close', '句子很接近，但遮住的词还不完全对。', reference, [], [target], [], 0.7);
  return result('wrong', `遮住的词是 ${target}。`, reference, [], [target], tokens(answer), 0.2);
}

const PHASE_INDEX = { fix: 1, translate: 2, situation: 3, speak: 3, cloze: 3 };
const PHASE_LABEL = {
  fix: '第 1 步 · 改错', translate: '第 2 步 · 中译英', situation: '第 3 步 · 情境输出',
  speak: '第 3 步 · 口头输出', cloze: '第 3 步 · 去提示',
};

export function reviewMeta(item, target = 0.9) {
  const data = dataOf(item);
  const entryType = item.entry_type || inferEntryType(data);
  let phase = null;
  let phaseIndex = null;
  let ask = '';
  let placeholder = '';
  let speak = '';
  let mode;
  let prompt;
  let reference;
  let hint;
  if (entryType === 'word') {
    const w = wordMeta(item);
    ({ mode, prompt, reference, ask, placeholder, speak } = w);
    hint = w.hint_zh;
  } else if (item.kind === 'mistake') {
    phase = mistakePhase(item);
    mode = phase;
    if (phase === 'cloze') {
      reference = sentenceReference(item, 'fix');
      [prompt] = cloze(reference);
      hint = '先回忆正确说法，再补全遮住的词。';
    } else {
      prompt = sentencePrompt(item, phase);
      reference = sentenceReference(item, phase);
      hint = text(data.explanation_zh) || '先自己说一遍，再看对比。';
      if (!prompt) {
        mode = 'cloze';
        phase = 'cloze';
        [prompt] = cloze(reference);
      }
    }
    phaseIndex = PHASE_INDEX[phase];
  } else {
    mode = 'produce';
    reference = sentenceReference(item, mode);
    prompt = sentencePrompt(item, mode);
    hint = text(data.usage_zh);
    if (!prompt) {
      mode = 'cloze';
      [prompt] = cloze(reference);
      hint = '补全遮住的词，也可以写出完整句子';
    }
  }
  return {
    entry_type: entryType, kind: item.kind ?? null, mode, ask, placeholder, speak,
    prompt, prompt_zh: prompt, reference, better: reference, hint_zh: hint,
    phase, phase_index: phaseIndex, phase_label: PHASE_LABEL[phase] ?? null,
    preview: previewRatings(item, null, target),
  };
}

/** Add what the client needs to show and rate one card (review, preview, fsrs). */
export function attachReview(item, target = 0.9) {
  const meta = reviewMeta(item, target);
  item.preview = meta.preview;
  delete meta.preview;
  item.review = meta;
  const info = fsrsInfo(item);
  item.fsrs = info;
  item.interval_days = info.interval_days;
  return item;
}

export const withTarget = attachReview;
