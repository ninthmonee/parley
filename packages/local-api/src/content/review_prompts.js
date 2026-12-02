/** Prompts used to fill missing practice fields on older notebook cards (mirror of content/review_prompts.py). */
import { isDict, slice } from '../core/py.js';
import { ERROR_TYPES } from './prompts.js';

export const ENRICH_SCHEMA = `{
  "prompt_zh": "a new Chinese sentence that asks the learner to use the same rule",
  "answer": "the primary natural English answer",
  "answers": ["primary answer", "another natural answer"],
  "situation_zh": "a concrete Chinese situation that asks for the same rule without revealing the answer"
}`;

const text = (value, limit = 400) => (typeof value === 'string' ? slice(value.trim(), 0, limit) : '');

function primaryText(data, entryType) {
  if (!isDict(data)) return '';
  const keys = entryType === 'word'
    ? ['headword', 'word', 'en', 'term', 'answer', 'corrected', 'text', 'original']
    : ['corrected', 'answer', 'en', 'text', 'original', 'word'];
  for (const key of keys) {
    const value = text(data[key]);
    if (value) return value;
  }
  return '';
}

/** Build a single prompt that fills only the missing practice fields. */
export function enrichMessages(item) {
  const data = isDict(item.data) ? item.data : {};
  const entryType = item.entry_type || (data.word ? 'word' : 'sentence');
  const original = text(data.original);
  const corrected = text(data.corrected) || primaryText(data, entryType);
  const explanation = text(data.explanation_zh || data.explanation);
  const errorType = data.type || '';
  const typeZh = ERROR_TYPES[errorType] ?? '';
  let task;
  let instruction;
  if (entryType === 'word') {
    const target = primaryText(data, 'word');
    task = `English word: "${target}". `
      + `Chinese meaning: "${text(data.meaning_zh || data.zh)}".`;
    instruction = 'Write one Chinese prompt that asks the learner to produce this word, '
      + '2-3 accepted English forms of the word, and one concrete Chinese situation '
      + 'where the learner would need to say it.';
  } else {
    task = `The learner previously wrote: "${original}".\n`
      + `The corrected version is: "${corrected}".\n`
      + `Error type: ${typeZh || errorType || 'grammar'}.\n`
      + `Explanation: "${explanation}".`;
    instruction = 'Write one NEW Chinese sentence that requires the same corrected grammar or usage. '
      + 'Write 2-3 distinct natural English answers (the primary one first). '
      + 'Write one concrete Chinese situation that asks the learner to say something '
      + 'using the same rule. The situation must not contain or reveal any English answer.';
  }
  const system = 'You create short retrieval-practice cards for a Chinese learner of English. '
    + 'Return JSON only, with exactly the requested keys. Do not add prose or code fences.';
  const user = `${task}

${instruction}

Schema:
${ENRICH_SCHEMA}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

function normalize(value) {
  let out = typeof value === 'string' ? value : '';
  out = out.normalize('NFKC').replace(/’/g, "'").replace(/‘/g, "'").replace(/`/g, "'");
  out = out.split(/\s+/).filter(Boolean).join(' ').toLowerCase();
  return out.replace(/[^a-z0-9']+/g, ' ').trim();
}

/** Keep the safe, expected fields from a model response. */
export function cleanEnrich(raw) {
  raw = isDict(raw) ? raw : {};
  const answers = [];
  const seen = new Set();
  let candidates = raw.answers;
  if (typeof candidates === 'string') candidates = [candidates];
  candidates = Array.isArray(candidates) ? candidates : [];
  for (const value of [...candidates, raw.answer]) {
    const t = text(value, 300);
    const key = normalize(t);
    if (t && key && !seen.has(key)) {
      seen.add(key);
      answers.push(t);
    }
  }
  return {
    prompt_zh: text(raw.prompt_zh, 300),
    answer: answers.length ? answers[0] : '',
    answers: answers.slice(0, 3),
    situation_zh: text(raw.situation_zh, 300),
  };
}
