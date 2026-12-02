/** Grammar topics, lessons and graded exercises (mirror of content/grammar.py). */
import { isDict, pyJson, truthy } from '../core/py.js';
import { EXERCISE_SCHEMA, EX_TYPES, GRAMMAR_GROUPS, GRAMMAR_TOPICS } from './data.generated.js';
import { list, text } from './prompts.js';
import { profileText, stripChars } from './shared.js';

export { EXERCISE_SCHEMA, EX_TYPES };
export const GROUPS = GRAMMAR_GROUPS;
export const TOPICS = GRAMMAR_TOPICS;
export const TOPIC = Object.fromEntries(TOPICS.map(t => [t[0], {
  key: t[0], group: t[1], title_zh: t[2], title_en: t[3], why_zh: t[4], error_types: t[5],
}]));

export function lessonMessages(topic, profile, level) {
  const system = 'You are an excellent English grammar teacher for adult Chinese speakers who need English for real conversations '
    + 'at work and in daily life. You explain clearly in Simplified Chinese, focus on what matters when speaking, and use '
    + 'natural, modern example sentences from work and everyday life. Reply with JSON only.';
  const user = `Write a compact lesson on: ${topic.title_en} (${topic.title_zh}).
Learner level: ${level}. Learner profile:
${profileText(profile)}

Return JSON:
{
  "summary_zh": "两三句话：这个语法点是什么、什么时候用",
  "rules": [
    {"title_zh": "规则名", "pattern": "a short formula, e.g. have/has + past participle",
      "explain_zh": "一两句解释，讲清楚和中文思维的差别",
      "examples": [{"en": "natural example", "zh": "中文"}]}
  ],
  "pitfalls": [{"wrong": "typical mistake a Chinese speaker makes", "right": "corrected", "why_zh": "原因"}],
  "speaking_tips_zh": ["在真实对话里怎么用、听起来更自然的小建议"],
  "contrast": {"title_zh": "最容易混淆的对比（没有则为空字符串）", "a": "sentence A", "b": "sentence B", "explain_zh": "区别"}
}
3-5 rules with 2-3 examples each, 3-5 pitfalls, 2-3 tips. Keep it practical, not academic.`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function cleanLesson(raw) {
  const contrast = isDict(raw.contrast) ? raw.contrast : {};
  const out = {
    summary_zh: text(raw.summary_zh, 800),
    rules: [],
    pitfalls: list(raw.pitfalls, 6).filter(p => isDict(p) && text(p.wrong) && text(p.right))
      .map(p => ({ wrong: text(p.wrong, 300), right: text(p.right, 300), why_zh: text(p.why_zh, 400) })),
    speaking_tips_zh: list(raw.speaking_tips_zh, 4).filter(t => text(t)).map(t => text(t, 300)),
    contrast: {
      title_zh: text(contrast.title_zh, 120), a: text(contrast.a, 300),
      b: text(contrast.b, 300), explain_zh: text(contrast.explain_zh, 500),
    },
  };
  for (const r of list(raw.rules, 6)) {
    if (!isDict(r) || !text(r.title_zh)) continue;
    out.rules.push({
      title_zh: text(r.title_zh, 120), pattern: text(r.pattern, 200), explain_zh: text(r.explain_zh, 600),
      examples: list(r.examples, 4).filter(e => isDict(e) && text(e.en)).map(e => ({ en: text(e.en, 300), zh: text(e.zh, 300) })),
    });
  }
  if (!out.rules.length) throw new Error('lesson has no rules');
  return out;
}

export function exerciseMessages(topics, profile, level, recentPrompts, count = 8) {
  const names = topics.map(t => `${t.key} = ${t.title_en} (${t.title_zh})`).join('; ');
  const mixed = topics.length > 1;
  const system = 'You write grammar exercises for an adult Chinese speaker learning English for real conversations at work and in '
    + 'daily life. Every sentence must sound like something people actually say. Reply with JSON only.';
  const user = `Grammar point${mixed ? 's' : ''}: ${names}
Learner level: ${level}. Learner profile:
${profileText(profile)}

Write exactly ${count} exercises${mixed ? ' spread across these points' : ''}, in this mix:
- 3 x "translate": prompt = a natural Chinese sentence (Simplified) that needs the grammar point in English.
- 2 x "fill": prompt = an English sentence with one blank written as ___ ; hint = base word or options; answers = only what fills the blank.
- 1 x "fix": prompt = an English sentence with exactly one typical Chinese-speaker error on this point; answers = the corrected full sentence.
- 1 x "transform": instruction_zh says how to rewrite (e.g. 改成被动语态、合成一句、改成更委婉的说法); prompt = the English sentence to rewrite.
- 1 x "situation": prompt = a short situation in Chinese (who, where, what you need); the learner answers with what they would say in English using the point.
All ${count} items tell ONE short story in order, like scenes of a mini drama with a beginning, a complication and an ending
(e.g. a client demo goes wrong and you fix it; a weekend trip where everything is late; your first week with a new flatmate).
The learner is the main character ("你"). Each item's context_zh moves the story forward, and each sentence is something
said or thought at that moment. Pick a story setting that is different from the recent prompts below; alternate between
work and daily-life stories across sessions.
Avoid repeating these recent prompts: ${recentPrompts.slice(0, 30).join('; ') || 'none'}
Return JSON exactly in this shape:
${EXERCISE_SCHEMA}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function cleanItems(raw, topicKeys) {
  const items = [];
  for (const it of list(raw.items, 12)) {
    if (!isDict(it)) continue;
    const kind = Object.prototype.hasOwnProperty.call(EX_TYPES, it.type) ? it.type : null;
    const answers = list(it.answers, 5).filter(a => text(a)).map(a => text(a, 400));
    if (!kind || !text(it.prompt) || !answers.length) continue;
    items.push({
      type: kind, topic: topicKeys.includes(it.topic) ? it.topic : topicKeys[0],
      context_zh: text(it.context_zh, 200),
      instruction_zh: text(it.instruction_zh, 200) || EX_TYPES[kind], prompt: text(it.prompt, 600),
      hint: text(it.hint, 200), answers, explanation_zh: text(it.explanation_zh, 500),
    });
  }
  if (items.length < 3) throw new Error('too few exercises');
  return items;
}

export function cleanStory(raw) {
  const st = isDict(raw.story) ? raw.story : {};
  return { title_zh: text(st.title_zh, 80), setup_zh: text(st.setup_zh, 400) };
}

export function checkMessages(item, answer) {
  const topic = TOPIC[item.topic] ?? {};
  const system = 'You grade one answer from a Chinese learner of English. Be fair, specific and encouraging. Reply with JSON only.';
  const user = `Grammar point: ${topic.title_en ?? ''} (${topic.title_zh ?? ''})
Exercise type: ${item.type} (${EX_TYPES[item.type]})
Instruction: ${item.instruction_zh}
Story moment: ${truthy(item.context_zh) ? item.context_zh : '-'}
Prompt: ${item.prompt}
Hint: ${truthy(item.hint) ? item.hint : '-'}
Reference answers: ${pyJson(item.answers)}
Learner's answer: "${answer}"

Judge mainly whether the learner used the grammar point correctly, and whether the sentence is grammatical and natural.
Accept any natural answer with the right meaning; it does not have to match the reference. Ignore capitalisation and final punctuation.
Return {"verdict": "correct" | "close" | "wrong",
         "feedback_zh": "一两句：对在哪里或错在哪里，指出具体的词",
         "better": "the learner's answer corrected with minimal changes (or the reference if it is far off)"}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export const normalize = s => stripChars(String(s || '').toLowerCase().replaceAll('’', "'"), ' .!?')
  .split(/\s+/).filter(Boolean).join(' ');

/** Exact matches need no model call. */
export function quickVerdict(item, answer) {
  const a = normalize(answer);
  return item.answers.some(x => a === normalize(x)) ? 'correct' : null;
}
