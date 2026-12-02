/**
 * All prompts in one place, plus validation of what models return.
 * Mirror of apps/api/src/parley/content/prompts.py — prompt text is identical
 * (the offline demo model parses it), keep both in sync.
 */
import { int, isDict, len, pyJson, round, slice, truthy, words } from '../core/py.js';
import { profileText, stripChars } from './shared.js';

export { profileText };

export const ERROR_TYPES = {
  tense: '时态', verb_form: '动词形式', agreement: '主谓一致', article: '冠词',
  preposition: '介词', plural: '单复数 / 可数', word_order: '语序', sentence: '句子结构',
  conditional: '条件 / 虚拟', modal: '情态动词', pronoun: '代词', word_choice: '用词',
  collocation: '搭配', other: '其他',
};

export const LEVELS = {
  A2: 'A2: use short, simple sentences and very common words; speak slowly and clearly.',
  B1: 'B1: use everyday vocabulary and mostly simple structures; avoid idioms or explain them by context.',
  B2: 'B2: speak naturally at normal pace with common idioms and phrasal verbs.',
  C1: 'C1: speak exactly as a native professional would, including idioms, indirectness and fast turn-taking.',
};

const S = value => (value === null || value === undefined ? '' : String(value));

/** Render the deterministic learner model for the scenario generator. */
export function learnerModelText(learnerProfile) {
  if (!isDict(learnerProfile)) return '';
  const lines = [];
  const summary = S(learnerProfile.profile_summary_zh).trim();
  if (summary) lines.push(`- Learner summary: ${summary}`);
  const focus = learnerProfile.focus_types || [];
  if (truthy(focus)) {
    const rendered = [];
    for (const item of focus) {
      if (!isDict(item)) continue;
      const rate = item.recurrence_rate;
      const rateText = typeof rate === 'number' ? `, recurrence ${round(rate * 100)}%` : '';
      rendered.push(`${item.type ?? 'other'} / ${item.label ?? ''} (${item.count ?? 0} recent cases${rateText})`);
    }
    if (rendered.length) lines.push('- Recurring errors / weakest skills: ' + rendered.join('; '));
  }
  const recent = learnerProfile.recent_functions || [];
  if (truthy(recent)) {
    lines.push('- Communication functions already covered recently: ' + recent
      .filter(isDict).map(item => S(item.label || item.key || '')).join('; '));
  }
  const gaps = truthy(learnerProfile.gap_function_details) ? learnerProfile.gap_function_details
    : (learnerProfile.gap_functions || []);
  const renderedGaps = [];
  for (const item of gaps) {
    if (isDict(item)) renderedGaps.push(`${item.label_en || item.key || ''} / ${item.label ?? ''}`);
    else if (truthy(item)) renderedGaps.push(S(item));
  }
  if (renderedGaps.length) lines.push('- Uncovered communication functions to rotate in: ' + renderedGaps.join('; '));
  const grammar = learnerProfile.grammar_focus || [];
  if (truthy(grammar)) {
    lines.push('- Grammar opportunities: ' + grammar.filter(isDict)
      .map(item => S(item.title_en || item.title_zh || item.key || '')).join('; '));
  }
  const difficulty = learnerProfile.recommended_difficulty;
  if (truthy(difficulty)) lines.push(`- Recommended difficulty: ${difficulty}/3`);
  if (truthy(learnerProfile.review_due)) lines.push(`- Review items due now: ${learnerProfile.review_due}`);
  const reasons = learnerProfile.reasons || [];
  if (truthy(reasons)) lines.push('- Why this is recommended: ' + reasons.slice(0, 3).map(S).join('; '));
  return lines.join('\n');
}

export const SCENARIO_SCHEMA = `{
  "scenarios": [
    {
      "category": "work" | "life",
      "title": "short English title, max 8 words",
      "title_zh": "中文标题",
      "setting_zh": "2-3 句中文：时间、地点、发生了什么",
      "your_role_zh": "学习者扮演谁",
      "partner": {"name": "first name", "gender": "female" | "male", "role": "English job/relationship",
                  "persona_zh": "性格与沟通风格，一句",
                  "voice": "how they sound, in English, for a voice actor: age, energy, warmth, pace, accent, mood today"},
      "goal_zh": "学习者必须达成的具体目标，一句",
      "success_criteria_zh": ["可检查的完成标准", "2-3 条"],
      "twist_zh": "对话中途对方会抛出的一个变数或阻力",
      "functions": ["communication function in English, e.g. polite disagreement"],
      "functions_zh": ["对应中文"],
      "grammar_focus_zh": "本场值得刻意用上的一个语法点，如：用 would/could 委婉请求",
      "key_phrases": [{"en": "useful phrase", "zh": "中文"}],
      "difficulty": 1 | 2 | 3,
      "minutes": 5-10,
      "opening_line": "partner's first spoken line, in character"
    }
  ]
}`;

export function scenarioMessages(profile, level, work, life, weak, avoid, custom = null, learnerProfile = null) {
  const weakText = truthy(weak) ? weak.join(', ') : 'none recorded yet';
  const avoidText = truthy(avoid) ? avoid.slice(0, 40).join('; ') : 'none';
  const learnerText = learnerModelText(learnerProfile);
  let learnerBlock = '';
  if (learnerText) {
    learnerBlock = `
Learner model (deterministic summary from the learner's recent practice; use it, but never mention it in the scenario):
${learnerText}

Use the learner model deliberately:
- Give the learner natural opportunities to work on their recurring errors and weakest skills.
- Rotate in the uncovered communication functions; do not keep repeating the same functions.
- Match the recommended difficulty when choosing stakes, speed and partner resistance.
- Keep work/life category and communication-function diversity across the whole set. Do not make every scenario target the same weakness.
`;
  }
  let ask;
  if (truthy(custom)) {
    ask = `Create exactly 1 scenario based on this request from the learner (it may be in Chinese):\n"""${custom}"""\n`
      + 'Pick category "work" or "life" to fit it.';
  } else {
    ask = `Create exactly ${work} "work" scenarios and ${life} "life" scenarios for today.\n`
      + 'Work: meetings, stand-ups, 1:1s, code/design reviews, disagreeing with a manager, negotiating deadlines, '
      + 'interviews, networking, presenting, client calls, Slack-style follow-ups said out loud, collaboration with creators or brands.\n'
      + 'Life: doctor/pharmacy, bank, landlord/repairs, customer service and returns, restaurants, neighbours, '
      + "small talk at parties, making friends, DMV/government office, travel problems, kids' school, gym, emergencies.\n"
      + 'Mix communication functions across the set (requesting, refusing, complaining, negotiating, clarifying, '
      + 'apologising, persuading, small talk, giving feedback, handling a misunderstanding). Vary difficulty.';
  }
  const system = 'You design realistic speaking-practice scenarios for an adult Chinese native speaker who wants to communicate '
    + 'confidently with native English speakers at work and in daily life. Every scenario must have a concrete goal '
    + 'the learner has to achieve through talking, and a partner who does not simply hand it to them. '
    + 'Reply with one JSON object only.';
  const user = `Learner profile:
${profileText(profile)}
- English level: ${level}

Grammar areas the learner has recently got wrong (weave chances to practise these into some scenarios): ${weakText}
Recent scenario titles to avoid repeating: ${avoidText}
${learnerBlock}

${ask}

Return JSON exactly in this shape:
${SCENARIO_SCHEMA}
Write *_zh fields in Simplified Chinese, all other text in natural English. key_phrases: 3-4 items. opening_line must suit level ${level}.`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

/** _text(): str(value).strip()[:limit], '' for None. */
export function text(value, limit = 600) {
  if (value === null || value === undefined) return '';
  let out = typeof value === 'string' ? value : (typeof value === 'boolean' ? (value ? 'True' : 'False') : String(value));
  out = out.trim();
  return len(out) > limit ? slice(out, 0, limit) : out;
}

/** _list(): value[:limit] for lists, else []. */
export const list = (value, limit = 6) => (Array.isArray(value) ? value.slice(0, limit) : []);

export function cleanScenario(raw) {
  if (!isDict(raw)) return null;
  const partner = isDict(raw.partner) ? raw.partner : {};
  const gender = ['female', 'male'].includes(partner.gender) ? partner.gender : '';
  const sc = {
    category: raw.category === 'life' ? 'life' : 'work',
    title: text(raw.title, 120),
    title_zh: text(raw.title_zh, 120),
    setting_zh: text(raw.setting_zh, 800),
    your_role_zh: text(raw.your_role_zh, 200),
    partner: {
      name: text(partner.name, 40) || 'Alex', role: text(partner.role, 80),
      gender, persona_zh: text(partner.persona_zh, 300), voice: text(partner.voice, 300),
    },
    goal_zh: text(raw.goal_zh, 300),
    success_criteria_zh: list(raw.success_criteria_zh, 4).filter(x => text(x)).map(x => text(x, 200)),
    twist_zh: text(raw.twist_zh, 300),
    functions: list(raw.functions, 4).filter(x => text(x)).map(x => text(x, 60)),
    functions_zh: list(raw.functions_zh, 4).filter(x => text(x)).map(x => text(x, 30)),
    grammar_focus_zh: text(raw.grammar_focus_zh, 200),
    key_phrases: list(raw.key_phrases, 5).filter(p => isDict(p) && text(p.en))
      .map(p => ({ en: text(p.en, 120), zh: text(p.zh, 120) })),
    difficulty: [1, 2, 3].includes(raw.difficulty) ? raw.difficulty : 2,
    minutes: Number.isInteger(raw.minutes) && raw.minutes >= 3 && raw.minutes <= 20 ? raw.minutes : 8,
    opening_line: text(raw.opening_line, 600),
  };
  if (!sc.title || !sc.goal_zh || !sc.opening_line) return null;
  return sc;
}

export const TAG_RULE = '- Your words are spoken by an expressive voice engine. Where a real person would, you may add at most one '
  + 'non-verbal cue per turn in square brackets, such as [laughs], [chuckles], [sighs], [exhales], [hesitates], '
  + '[clears throat]. Use them sparingly and never for anything you would say out loud.\n';

export const DIFFICULTY = {
  1: 'Be cooperative and patient. If the learner struggles, help the conversation along with a simple question.',
  2: 'Be realistic: you have your own priorities, push back once or twice, and need to be convinced.',
  3: 'Be tough: busy, skeptical and direct. Raise objections, push back repeatedly, ask pointed follow-up questions, and only '
    + 'give in to requests that are clear, polite and well argued. Never rude or abusive.',
};
export const LISTENING = 'LISTENING CHALLENGE for this conversation: talk at natural native speed with more idioms, phrasal verbs and casual '
  + "reductions (gonna, wanna, kinda, y'know); sometimes use a longer sentence with an aside; and once or twice cut in "
  + 'before the learner has fully finished ("Sorry, wait—", "Hang on, so…"). Still keep each turn to 1-3 sentences.';

export function roleplaySystem(sc, level, tags = false, difficulty = null, listening = false, summary = null) {
  const p = sc.partner;
  const levelOf = [1, 2, 3].includes(difficulty) ? difficulty : (sc.difficulty ?? 2);
  const memory = sc.memory || [];
  const shared = truthy(memory)
    ? '\nShared history (you remember these events; bring them up naturally when relevant, never recite them):\n'
      + memory.map(m => `- ${m}`).join('\n') + '\n'
    : '';
  const compact = truthy(summary)
    ? '\nEarlier in this conversation (older turns were compacted; treat this as your memory):\n' + summary.trim() + '\n'
    : '';
  return `You are ${p.name}, ${p.role}, in a realistic spoken conversation. Persona: ${p.persona_zh}
Scene (written in Chinese for the designer): ${sc.setting_zh}
The other person is the learner, playing: ${sc.your_role_zh}
Their goal (you know it as the scene designer, but your character does not make it easy): ${sc.goal_zh}
After two or three exchanges, naturally introduce this complication: ${sc.twist_zh}
${shared}
${compact}
How to play it: ${DIFFICULTY[levelOf]}
${listening ? LISTENING : ''}

Rules:
- Stay fully in character. Speak like a real native speaker in this exact situation, not like a written text or an assistant:
  contractions, short reactions ("Oh.", "Got it.", "Hmm, okay."), occasional fillers ("well", "um", "you know", "I mean"),
  the odd self-correction or trailing thought, and emotion that fits your persona and the moment. Keep it easy to follow.
- Language level: ${LEVELS[level] ?? LEVELS.B2}
- Keep each turn short: 1-3 sentences. End most turns with something the learner must respond to.
- Never correct or comment on the learner's English, never explain grammar, never use Chinese, never say you are an AI.
- If the learner is unclear or writes Chinese, react the way a real person would (e.g. ask what they mean).
- Make them work for the goal: they should have to ask, explain, push back or negotiate. Be realistic, not hostile.
- When the goal is clearly reached or clearly impossible and the talk comes to a natural close, give a natural closing line and put [[END]] at the very end.
${tags ? TAG_RULE : ''}- Output only your spoken words: no name prefix, no stage directions, no quotation marks.`;
}

export function roleplayMessages(sc, level, history, tags = false, difficulty = null, listening = false, summary = null) {
  const msgs = [
    { role: 'system', content: roleplaySystem(sc, level, tags, difficulty, listening, summary) },
    { role: 'user', content: '[The scene begins. Say your first line.]' },
  ];
  for (const m of history) msgs.push({ role: m.role === 'partner' ? 'assistant' : 'user', content: m.content });
  return msgs;
}

/** The conversation as text; with `live`, add the live check the learner saw. */
export function transcript(history, partnerName, live = false) {
  const out = [];
  let n = 0;
  for (const m of history) {
    if (m.role === 'user') {
      n += 1;
      out.push(`[Learner turn ${n}] ${m.content}`);
      const fb = live ? m.feedback : null;
      if (isDict(fb)) {
        if (truthy(fb.ok)) out.push('    (live check shown to the learner: OK)');
        else if (truthy(fb.corrected)) {
          const note = truthy(fb.note_zh) ? ` - ${fb.note_zh}` : '';
          out.push(`    (live check shown to the learner: corrected to "${fb.corrected}"${note})`);
        }
      }
    } else {
      out.push(`[${partnerName}] ${m.content}`);
    }
  }
  return out.join('\n');
}

/** Corrections this learner marked as wrong, so the model does not repeat them. */
export function disputedBlock(disputed) {
  if (!truthy(disputed)) return '';
  const lines = disputed.slice(0, 8).map(d => `- "${d.original}" -> "${d.corrected}"`).join('\n');
  return 'The learner marked these earlier corrections as wrong (they were acceptable English). '
    + `Do not flag the same thing again:\n${lines}\n`;
}

export function checkMessages(sc, prevLine, sentence, disputed = null) {
  const system = 'You are a precise but kind English coach for a Chinese learner. Judge one line the learner just said in a '
    + 'spoken role-play. Flag real grammar errors and clearly unnatural phrasing; ignore capitalisation, punctuation '
    + 'and acceptable casual speech. Reply with JSON only.';
  const user = `Situation: ${sc.setting_zh}
${disputedBlock(disputed)}The other person said: ${prevLine}
The learner replied: ${sentence}

Return:
{"ok": true|false, "corrected": "minimal correction of the learner's line (same as original if ok)",
  "natural": "how a native speaker would most likely say it here (may equal corrected)",
  "note_zh": "一句中文说明问题（ok 时写一句简短肯定或空字符串）"}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function hintMessages(sc, history, draft, summary = null) {
  const system = 'You help a Chinese learner who is stuck in an English role-play. Reply with JSON only.';
  let ask;
  if (draft.trim()) {
    ask = `The learner wants to say this (may be Chinese, broken English or a mix): """${draft}"""\n`
      + 'Give 3 ways to say what they mean right now, in this conversation.';
  } else {
    ask = 'The learner does not know what to say next. Suggest what to do next and give 3 lines they could say.';
  }
  const summaryBlock = truthy(summary) ? `Earlier conversation summary:\n${summary}\n` : '';
  const user = `Scene: ${sc.setting_zh}
Learner plays: ${sc.your_role_zh}. Goal: ${sc.goal_zh}
${summaryBlock}
Conversation so far:
${transcript(history, sc.partner.name)}

${ask}
Return:
{"tip_zh": "一句中文：下一步沟通策略",
  "options": [{"style": "直接 | 礼貌 | 地道口语", "en": "the line", "zh": "中文意思"}]}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export const DEBRIEF_SCHEMA = `{
  "task": {"achieved": "yes" | "partial" | "no", "summary_zh": "一两句：目标完成情况",
           "criteria": [{"text_zh": "标准原文", "met": true | false, "note_zh": "依据"}]},
  "scores": {"task": 0-100, "grammar": 0-100, "naturalness": 0-100, "tone": 0-100},
  "score_evidence": {"task": "引用学习者原句或完成标准作为打分依据",
                     "grammar": "引用具体错误或说明没有发现错误",
                     "naturalness": "引用不自然表达或说明为何自然",
                     "tone": "引用语气/场合判断依据"},
  "score_confidence": 1-5,
  "overall_zh": "2-3 句总体点评，最后一句给出最优先改进的一件事",
  "corrections": [
    {"turn": 1, "original": "exact words the learner wrote (the clause with the error)",
     "corrected": "minimal correction", "type": "ERROR_TYPE",
     "explanation_zh": "为什么错、规则是什么，一两句",
     "practice": {"prompt_zh": "一个新的中文句子，要求用同一结构翻成英文",
                 "answer": "reference English answer",
                 "answers": ["another natural answer", "a third natural answer"],
                 "situation_zh": "一个更具体的新情境，要求学习者用同一结构说出来"}}
  ],
  "upgrades": [{"turn": 1, "original": "learner's correct but unnatural line", "better": "how a native would say it", "why_zh": "差别在哪"}],
  "tone": [{"turn": 1, "note_zh": "语气/场合问题", "alternative": "better line"}],
  "expressions": [{"en": "expression worth learning for this situation", "zh": "中文", "usage_zh": "什么时候用", "example": "example sentence"}],
  "listening": [{"quote": "one sentence copied exactly from the other person's lines",
                 "question_zh": "关于这句话意思的中文理解题", "options_zh": ["选项 A", "选项 B", "选项 C"],
                 "answer": 0, "explain_zh": "为什么是这个答案，点出关键词"}],
  "next_focus_zh": "下一次练习最该注意的一点",
  "recap_en": "2-3 sentences, story-style, of what happened and what was agreed, calling the learner 'you' (used as memory for later episodes)"
}`;

export const SCORE_ANCHORS = {
  '0-29': '无法完成任务；几乎没有可理解的有效表达。',
  '30-49': '只能片段式表达；关键信息缺失或被严重语法问题阻断。',
  '50-64': '基本能沟通，但需要对方大量配合；错误明显且反复出现。',
  '65-79': '任务基本有效；表达可理解，但仍有明显错误或不自然之处。',
  '80-89': '沟通清楚自然；只有少量不影响理解的问题。',
  '90-100': '稳定、自然、得体；能处理细节和隐含语气，接近目标场景的母语表现。',
};

export const SCORING_RUBRIC = `SCORING RUBRIC (apply the same anchors to every attempt):
- 0-29: ${SCORE_ANCHORS['0-29']}
- 30-49: ${SCORE_ANCHORS['30-49']}
- 50-64: ${SCORE_ANCHORS['50-64']}
- 65-79: ${SCORE_ANCHORS['65-79']}
- 80-89: ${SCORE_ANCHORS['80-89']}
- 90-100: ${SCORE_ANCHORS['90-100']}

Calibration rules:
- task must agree with task.achieved: no <= 49; partial 50-79; yes >= 70.
- A "yes" with fewer than two thirds of the success criteria met cannot score 70 or above.
- Base grammar on error density, not one isolated slip: 0 errors should not score below 70 after at least 3 learner turns; many errors per turn must cap the score.
- naturalness below 80 requires at least one concrete upgrade or explanation.
- tone below 80 requires at least one concrete register/politeness issue.
- Do not give 90+ unless the learner shows control, natural phrasing and appropriate tone across the whole conversation.
- score_evidence must quote or precisely point to learner language. score_confidence is 1 (weak evidence) to 5 (strong evidence).
`;

export const PROGRESS_SCHEMA = `"progress": {
    "summary_zh": "一两句：和上一次相比进步在哪、还差在哪",
    "fixed": [{"before": "the learner's line from last time", "after": "the matching better line this time", "note_zh": "改好了什么"}],
    "still": [{"issue_zh": "上次的问题这次仍然出现", "example": "the line this time where it happened"}]
  }`;

/** Compact older turns into a durable, factual conversation memory. */
export function summaryMessages(previousSummary, history) {
  const lines = history.map(message => {
    const who = message.role === 'user' ? 'Learner' : 'Partner';
    const content = S(message.content).trim();
    return `[${who}] ${slice(content, 0, 500)}`;
  });
  const prior = truthy(previousSummary) ? `Previous summary:\n${previousSummary}\n\n` : '';
  const system = 'You maintain a compact memory for an ongoing role-play. Preserve facts, names, promises, numbers, '
    + 'decisions, unresolved problems and the emotional tone. Do not add advice or new events. Reply in English '
    + 'with short bullet points only.';
  const user = `${prior}New conversation turns to merge:
${lines.join('\n')}

Return an updated memory of at most 150 words. Use bullets and keep the learner's exact commitments when they matter.`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

function previousBlock(sc, previous) {
  if (!truthy(previous)) return '';
  const issues = previous.debrief.corrections.map(c => `- ${c.original} -> ${c.corrected} (${c.type})`);
  issues.push(...previous.debrief.upgrades.map(u => `- ${u.original} -> ${u.better}`));
  const summary = previous.context_summary;
  const summaryLine = truthy(summary) ? `Earlier summary of that attempt:\n${summary}\n\n` : '';
  return `This is a retry of the same scenario. The learner's previous attempt:
${summaryLine}
${transcript(previous.messages, sc.partner.name)}
Issues found last time:
${issues.join('\n') || '- none'}
Fill "progress": pair lines from last time with the matching improved lines this time (max 5; only real improvements),
and list issues from last time that appear again (max 4). Be concrete.

`;
}

export function debriefMessages(sc, level, history, previous = null, summary = null, disputed = null) {
  const types = Object.keys(ERROR_TYPES).join(', ');
  const system = "You are an expert English communication coach reviewing a Chinese learner's role-play. Be specific, accurate "
    + 'and encouraging, never invent errors, and explain in Simplified Chinese. Reply with JSON only.';
  const summaryBlock = truthy(summary) ? `Earlier conversation summary:\n${summary}\n` : '';
  const schema = !truthy(previous) ? DEBRIEF_SCHEMA
    : DEBRIEF_SCHEMA.slice(0, -2) + ',' + '\n' + '  ' + PROGRESS_SCHEMA + '\n' + '}';
  const user = `Scenario: ${sc.title} / ${sc.title_zh}
Setting: ${sc.setting_zh}
Learner role: ${sc.your_role_zh}
Goal: ${sc.goal_zh}
Success criteria: ${pyJson(sc.success_criteria_zh)}
Learner level: ${level}
${summaryBlock}

Transcript:
${transcript(history, sc.partner.name, true)}

Review only the learner's turns.
- Some learner lines carry the live check the learner already saw during the conversation. Stay consistent with it:
  include every real error the live check corrected, with the same fix. Only flag a line the live check accepted when
  the error is clear, and say so in explanation_zh ("对话中没有标出").
${disputedBlock(disputed)}- listening: 2 multiple-choice questions (3 options each) that check whether the learner understood what the other
  person said: a key fact, a request, or an implied meaning. "quote" must be copied exactly from the other person's
  lines; the question must be answerable only by understanding that English sentence.
- corrections: every real grammar error (max 10, most important first). "original" must be copied exactly from the learner's words. "type" must be one of: ${types}. Do not flag acceptable casual spoken English. Each needs a practice item that drills the same rule in a new context.
- Each practice item must include prompt_zh, one primary answer, 2-3 accepted answers in "answers", and a distinct "situation_zh" that asks the learner to use the same rule in a concrete situation. The situation must not reveal the answer.
- upgrades: up to 5 lines that are grammatical but sound non-native or unclear.
- tone: up to 3 moments where politeness, directness or register did not fit the situation (empty if none).
- expressions: 3-5 phrases a fluent speaker would use in this situation that the learner did not use.
- scores: task = how well the goal was achieved; grammar = accuracy; naturalness = idiomatic, native-like; tone = appropriate register. Be honest; an empty or one-line attempt scores low.
${SCORING_RUBRIC}
${previousBlock(sc, previous)}Return JSON exactly in this shape:
${schema}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

function score(v) {
  try {
    if (v === null || v === undefined || (typeof v === 'object')) return 0;
    const f = typeof v === 'string' ? Number(v.trim()) : Number(v);
    if (typeof v === 'string' && (!v.trim() || Number.isNaN(f))) return 0;
    if (!Number.isFinite(f)) return 0;
    return Math.max(0, Math.min(100, int(round(f))));
  } catch {
    return 0;
  }
}

const turn = v => (Number.isInteger(v) && typeof v !== 'boolean' && v > 0 ? v : 0);

export const RUBRIC_VERSION = '2026-12-02.1';

function evidence(raw) {
  const data = isDict(raw.score_evidence) ? raw.score_evidence : {};
  return Object.fromEntries(['task', 'grammar', 'naturalness', 'tone'].map(key => [key, text(data[key], 300)]));
}

/**
 * Apply deterministic bounds so equal performance gets comparable scores
 * (task score vs. achieved, grammar vs. error density, ...).
 */
export function calibrateScores(out, history) {
  const turns = (history || []).filter(m => m.role === 'user' && S(m.content).trim());
  const learnerTurns = turns.length;
  const wordCount = turns.reduce((n, m) => n + words(m.content).length, 0);
  const { scores } = out;
  const corrections = out.corrections.length;
  const upgrades = out.upgrades.length;
  const toneIssues = out.tone.length;
  const { criteria } = out.task;
  const met = criteria.filter(item => truthy(item.met)).length;
  const ratio = criteria.length ? met / criteria.length : null;
  const adjustments = [];

  const change = (key, value, reason) => {
    value = Math.max(0, Math.min(100, int(round(value))));
    if (value !== scores[key]) {
      adjustments.push({ score: key, from: scores[key], to: value, reason_zh: reason });
      scores[key] = value;
    }
  };

  if (!learnerTurns) {
    for (const key of Object.keys(scores)) change(key, 0, '没有可评估的学习者发言');
    out.task.achieved = 'no';
  } else {
    const { achieved } = out.task;
    if (achieved === 'no') change('task', Math.min(scores.task, 49), '目标未达成，任务分不超过 49');
    else if (achieved === 'partial') change('task', Math.min(Math.max(scores.task, 50), 79), '目标部分达成，任务分限制在 50–79');
    else if (ratio !== null && ratio < 2 / 3) change('task', Math.min(scores.task, 69), '目标声称达成，但完成标准不足三分之二');
    else change('task', Math.max(scores.task, 70), '目标已达成，任务分至少为 70');

    const errorRate = corrections / learnerTurns;
    const grammarCap = corrections === 0 ? 100
      : errorRate <= 0.15 ? 92 : errorRate <= 0.3 ? 82 : errorRate <= 0.5 ? 70 : 55;
    change('grammar', Math.min(scores.grammar, grammarCap),
      `每轮纠错密度 ${corrections}/${learnerTurns}，语法分上限 ${grammarCap}`);
    if (corrections === 0 && learnerTurns >= 3) {
      change('grammar', Math.max(scores.grammar, 70), '至少 3 轮且未发现语法错误，语法分至少为 70');
    }

    const upgradeRate = upgrades / learnerTurns;
    const naturalCap = upgrades === 0 ? 100 : upgradeRate <= 0.2 ? 90 : upgradeRate <= 0.4 ? 82 : 75;
    change('naturalness', Math.min(scores.naturalness, naturalCap),
      `地道度问题 ${upgrades}/${learnerTurns}，地道分上限 ${naturalCap}`);

    const toneRate = toneIssues / learnerTurns;
    const toneCap = toneIssues === 0 ? 100 : toneRate <= 0.2 ? 90 : toneRate <= 0.4 ? 82 : 75;
    change('tone', Math.min(scores.tone, toneCap), `语气问题 ${toneIssues}/${learnerTurns}，语气分上限 ${toneCap}`);
  }

  const ev = evidence({ score_evidence: out.score_evidence });
  let confidence;
  try { confidence = truthy(out.score_confidence) ? int(out.score_confidence) : 0; } catch { confidence = 0; }
  if (!(confidence >= 1 && confidence <= 5)) confidence = learnerTurns >= 3 ? 3 : 2;
  if (!Object.values(ev).some(truthy)) confidence = Math.min(confidence, 2);
  out.score_meta = {
    rubric_version: RUBRIC_VERSION,
    anchors: SCORE_ANCHORS,
    signals: {
      learner_turns: learnerTurns,
      learner_words: wordCount,
      corrections,
      correction_rate: learnerTurns ? round(corrections / learnerTurns, 2) : 0,
      upgrades,
      tone_issues: toneIssues,
      criteria_met: met,
      criteria_total: criteria.length,
      criteria_ratio: ratio !== null ? round(ratio, 2) : null,
    },
    evidence: ev,
    confidence,
    adjustments,
  };
  return out;
}

/** Up to 2 comprehension questions whose quote really is the partner's words. */
export function listening(value, history = null) {
  const partner = (history || []).filter(m => m.role === 'partner').map(m => m.content).join(' ');
  const out = [];
  for (const q of list(value, 4)) {
    if (!isDict(q)) continue;
    const quote = text(q.quote, 400);
    const options = list(q.options_zh, 4).map(o => text(o, 200)).filter(Boolean);
    const { answer } = q;
    if (!quote || !text(q.question_zh) || options.length < 2) continue;
    if (!Number.isInteger(answer) || typeof answer === 'boolean' || !(answer >= 0 && answer < options.length)) continue;
    if (history !== null && !partner.toLowerCase().includes(stripChars(quote, ' .!?"').toLowerCase())) continue;
    out.push({ quote, question_zh: text(q.question_zh, 300), options_zh: options, answer, explain_zh: text(q.explain_zh, 300) });
  }
  return out.slice(0, 2);
}

export function cleanDebrief(raw, history = null) {
  const task = isDict(raw.task) ? raw.task : {};
  const scores = isDict(raw.scores) ? raw.scores : {};
  const out = {
    task: {
      achieved: ['yes', 'partial', 'no'].includes(task.achieved) ? task.achieved : 'partial',
      summary_zh: text(task.summary_zh, 600),
      criteria: list(task.criteria, 5).filter(isDict)
        .map(c => ({ text_zh: text(c.text_zh, 200), met: truthy(c.met), note_zh: text(c.note_zh, 300) })),
    },
    scores: Object.fromEntries(['task', 'grammar', 'naturalness', 'tone'].map(k => [k, score(scores[k])])),
    score_evidence: evidence(raw),
    score_confidence: raw.score_confidence ?? null,
    overall_zh: text(raw.overall_zh, 1000),
    corrections: [],
    upgrades: [],
    tone: [],
    expressions: [],
    next_focus_zh: text(raw.next_focus_zh, 300),
    recap_en: text(raw.recap_en, 800),
    listening: listening(raw.listening, history),
  };
  const prog = isDict(raw.progress) ? raw.progress : null;
  if (truthy(prog)) {
    out.progress = {
      summary_zh: text(prog.summary_zh, 500),
      fixed: list(prog.fixed, 6).filter(f => isDict(f) && text(f.before) && text(f.after))
        .map(f => ({ before: text(f.before), after: text(f.after), note_zh: text(f.note_zh, 300) })),
      still: list(prog.still, 5).filter(x => isDict(x) && text(x.issue_zh))
        .map(x => ({ issue_zh: text(x.issue_zh, 300), example: text(x.example) })),
    };
  }
  for (const c of list(raw.corrections, 12)) {
    if (!isDict(c) || !text(c.original) || !text(c.corrected)) continue;
    const practice = isDict(c.practice) ? c.practice : {};
    const answers = [];
    const seen = new Set();
    for (let value of list(practice.answers, 4)) {
      value = text(value, 300);
      const key = value.toLowerCase();
      if (value && !seen.has(key)) {
        seen.add(key);
        answers.push(value);
      }
    }
    const answer = text(practice.answer, 300) || (answers.length ? answers[0] : '');
    out.corrections.push({
      turn: turn(c.turn), original: text(c.original), corrected: text(c.corrected),
      type: Object.prototype.hasOwnProperty.call(ERROR_TYPES, c.type) ? c.type : 'other',
      explanation_zh: text(c.explanation_zh),
      practice: {
        prompt_zh: text(practice.prompt_zh, 300),
        answer,
        answers: answers.slice(0, 3),
        situation_zh: text(practice.situation_zh, 300),
      },
    });
  }
  for (const u of list(raw.upgrades, 6)) {
    if (isDict(u) && text(u.original) && text(u.better)) {
      out.upgrades.push({ turn: turn(u.turn), original: text(u.original), better: text(u.better), why_zh: text(u.why_zh) });
    }
  }
  for (const t of list(raw.tone, 4)) {
    if (isDict(t) && text(t.note_zh)) {
      out.tone.push({ turn: turn(t.turn), note_zh: text(t.note_zh), alternative: text(t.alternative) });
    }
  }
  for (const e of list(raw.expressions, 6)) {
    if (isDict(e) && text(e.en)) {
      out.expressions.push({ en: text(e.en, 200), zh: text(e.zh, 200), usage_zh: text(e.usage_zh, 300), example: text(e.example, 300) });
    }
  }
  if (history !== null) calibrateScores(out, history);
  return out;
}

export function reviewCheckMessages(item, mode, answer) {
  const d = item.data;
  let task;
  if (item.kind === 'mistake' && mode === 'fix') {
    task = `The learner previously said: "${d.original}" (error type: ${ERROR_TYPES[d.type] ?? 'other'}). `
      + `They must now say it correctly. Reference: "${d.corrected}".`;
  } else if (item.kind === 'mistake') {
    task = 'The learner must translate into English, using the rule they got wrong before '
      + `(${d.explanation_zh ?? ''}): "${d.practice.prompt_zh}". Reference: "${d.practice.answer}".`;
  } else {
    task = `The learner must say something meaning "${d.zh ?? ''}" (${d.usage_zh ?? ''}). `
      + `Target expression: "${d.en}". Example: "${d.example ?? ''}".`;
  }
  const system = 'You check one short answer from a Chinese learner of English. Reply with JSON only.';
  const user = `${task}
Learner's answer: "${answer}"

Accept any grammatical, natural answer that conveys the meaning and uses the target rule or expression; it need not match the reference.
Return {"verdict": "correct" | "close" | "wrong", "feedback_zh": "一两句中文反馈", "better": "a model answer"}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function translateMessages(sc, prev, line) {
  const system = 'You translate one spoken English line into natural Simplified Chinese for a learner. Reply with JSON only.';
  const user = `Situation: ${sc.setting_zh}
Previous line: ${truthy(prev) ? prev : '-'}
Line to translate: ${line}
Return {"zh": "自然的中文翻译", "note_zh": "如果有俚语、习语或言外之意，用一句话解释；没有则为空字符串"}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function lookupMessages(textValue, context) {
  const system = 'You are a concise English dictionary for Chinese learners. Explain the word or phrase as used in the given '
    + 'sentence. Reply with JSON only.';
  const user = `Word or phrase: ${textValue}
Sentence: ${context}
Return {"headword": "the dictionary form", "ipa": "/US IPA/", "pos": "part of speech",
"meaning_zh": "在这句话里的意思", "usage_zh": "一句：常见用法或搭配", "example": "one short natural example sentence",
"example_zh": "例句翻译"}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function themeMessages(description) {
  const system = 'You design accessible UI color themes for a calm English-learning app. Reply with one JSON object only. '
    + 'Use only 6-digit hex colors. Keep body text readable on both paper and card backgrounds.';
  const user = `Design a theme from this request (it may be Chinese):
"""${description}"""

Return:
{"name_zh": "短主题名", "description_zh": "一句设计说明",
  "colors": {"paper": "#RRGGBB", "sheet": "#RRGGBB", "ink": "#RRGGBB", "muted": "#RRGGBB",
              "accent": "#RRGGBB", "rule": "#RRGGBB", "gold": "#RRGGBB", "wrong": "#RRGGBB", "right": "#RRGGBB"}}
paper is the page background, sheet is cards, ink is primary text, muted is secondary text, accent is the main highlight.`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}
