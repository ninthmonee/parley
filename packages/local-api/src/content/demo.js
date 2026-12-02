/**
 * The offline "demo" model: canned but plausible answers, chosen by parsing the
 * prompt text, so the whole app works without an API key (mirror of content/demo.py).
 */
import {
  DEMO_GRAMMAR_ITEMS as GRAMMAR_ITEMS, DEMO_GRAMMAR_LESSON as GRAMMAR_LESSON, DEMO_PARTNER_LINES as PARTNER_LINES,
  DEMO_RULES as RULES, DEMO_SCENARIOS as SCENARIOS, DEMO_SERIES as SERIES,
} from './data.generated.js';
import { slice } from '../core/py.js';
import { stripChars } from './shared.js';

export { GRAMMAR_ITEMS, GRAMMAR_LESSON, PARTNER_LINES, SCENARIOS, SERIES };


export function findErrors(textValue) {
  const found = [];
  for (const [pattern, fix, kind, why] of RULES) {
    const m = new RegExp(pattern, 'i').exec(textValue);
    if (m) {
      const original = m[0];
      const corrected = fix ?? original.replaceAll("don't", "doesn't");
      const sentences = textValue.split(/(?<=[.!?])\s+/);
      const clause = sentences.find(s => s.includes(original)) ?? textValue;
      found.push([clause, clause.replaceAll(original, corrected), kind, why]);
    }
  }
  return found;
}

const findAll = (re, s) => [...s.matchAll(re)];

export function respond(task, messages) {
  const last = messages.length ? messages[messages.length - 1].content : '';
  const json = value => JSON.stringify(value);
  if (task === 'scenarios') {
    const m = /exactly (\d+) "work" scenarios and (\d+) "life"/.exec(last);
    const [work, life] = m ? [Number(m[1]), Number(m[2])] : [3, 3];
    const picks = [...SCENARIOS.filter(s => s.category === 'work').slice(0, work),
      ...SCENARIOS.filter(s => s.category === 'life').slice(0, life)];
    return json({ scenarios: picks });
  }
  if (task === 'scenario_custom') return json({ scenarios: [SCENARIOS[3]] });
  if (task === 'roleplay') {
    const n = messages.filter(m => m.role === 'user').length - 2;
    return PARTNER_LINES[Math.max(0, Math.min(n, PARTNER_LINES.length - 1))];
  }
  if (task === 'check') {
    const m = /The learner replied: (.*)/.exec(last);
    const sentence = m ? m[1] : '';
    const errs = findErrors(sentence);
    if (errs.length) {
      const [clause, fixed, , why] = errs[0];
      const corrected = sentence.replaceAll(clause, fixed);
      return json({ ok: false, corrected, natural: corrected, note_zh: why });
    }
    return json({ ok: true, corrected: sentence, natural: sentence, note_zh: '' });
  }
  if (task === 'hint') {
    return json({
      tip_zh: '先表示理解对方，再具体说出你的顾虑，最后给一个替代方案。',
      options: [
        { style: '直接', en: "I don't think that's realistic.", zh: '我觉得这不太现实。' },
        { style: '礼貌', en: "I understand the pressure, but I'm worried we'd be cutting corners on testing.", zh: '我理解压力，但我担心我们会在测试上偷工减料。' },
        { style: '地道口语', en: "Honestly, that's a stretch. Can we talk about scope?", zh: '说实话有点勉强。我们能聊聊范围吗？' },
      ],
    });
  }
  if (task === 'context_summary') {
    const turns = findAll(/\[(?:Learner|Partner)\] (.*)/g, last).map(m => m[1]);
    const kept = slice(turns.slice(-6).join(' / '), 0, 700);
    return `- Earlier conversation: ${kept || 'The conversation had just started.'}\n- Continue from the last unresolved point.`;
  }
  if (task === 'debrief') {
    const transcript = (last.includes('Transcript:') ? last.split('Transcript:').slice(1).join('Transcript:') : last)
      .split('Review only')[0];
    const lines = findAll(/\[Learner turn (\d+)\] (.*)/g, transcript).map(m => [m[1], m[2]]);
    let before = [];
    if (last.includes('previous attempt:')) {
      const part = last.split('previous attempt:').slice(1).join('previous attempt:').split('Issues found')[0];
      before = findAll(/\[Learner turn \d+\] (.*)/g, part).map(m => m[1]);
    }
    const corrections = [];
    for (const [turn, textValue] of lines) {
      for (const [clause, fixed, kind, why] of findErrors(textValue)) {
        corrections.push({
          turn: Number(turn), original: clause, corrected: fixed, type: kind, explanation_zh: why,
          practice: { prompt_zh: '我们下周再讨论这个问题吧。', answer: "Let's discuss this next week." },
        });
      }
    }
    if (!corrections.length && lines.length) {
      const [turn, textValue] = lines[0];
      corrections.push({
        turn: Number(turn), original: textValue, corrected: textValue.replace(/\.+$/, '') + '.', type: 'other',
        explanation_zh: '演示模式：这里会显示真实批改。配置 API 后会逐句分析你的语法。',
        practice: { prompt_zh: '如果我们早点开始，就能按时完成。', answer: 'If we had started earlier, we could have finished on time.' },
      });
    }
    const upgrades = [];
    if (lines.length) {
      const lastLine = lines[lines.length - 1];
      upgrades.push({
        turn: Number(lastLine[0]), original: lastLine[1], better: 'Would it work if we split it into two phases?',
        why_zh: '用疑问句提方案比直接下结论更容易让对方接受。',
      });
    }
    const n = lines.length;
    const out = {
      task: {
        achieved: n < 4 ? 'partial' : 'yes', summary_zh: '你说明了顾虑，也提出了方案，但没有明确确认下一步。',
        criteria: [
          { text_zh: '清楚说出至少一个具体风险', met: true, note_zh: '提到了测试不足。' },
          { text_zh: '提出一个替代方案', met: n >= 2, note_zh: '建议分阶段上线。' },
          { text_zh: '和经理确认下一步', met: n >= 4, note_zh: '结尾没有明确谁做什么。' },
        ],
      },
      scores: { task: Math.min(90, 40 + n * 10), grammar: 72, naturalness: 64, tone: 80 },
      overall_zh: '整体沟通清楚，态度得体。主要问题是句子偏直白，少了缓冲语。最优先的一件事：提异议前先加一句表示理解的话。',
      corrections: corrections.slice(0, 10), upgrades,
      tone: n ? [{ turn: 1, note_zh: '一开口就说 No 显得生硬，对上级可以先缓冲。', alternative: 'I see why they want that, but I have a concern.' }] : [],
      expressions: [
        { en: "I'd rather flag it now than later.", zh: '我宁愿现在就把问题提出来。', usage_zh: '提前预警风险时', example: "I'd rather flag it now than later — testing isn't done." },
        { en: 'What if we...?', zh: '要不我们……？', usage_zh: '用提问的方式给出方案，更委婉', example: 'What if we shipped the core features first?' },
        { en: 'Can we align on next steps?', zh: '我们确认一下下一步？', usage_zh: '会议或讨论收尾时', example: 'Before we hop off, can we align on next steps?' },
      ],
      listening: [
        {
          quote: 'Can you walk me through that a bit more?', question_zh: '对方这句话想让你做什么？',
          options_zh: ['详细解释一下你的意思', '带他在公司里走一圈', '把文件发给他'], answer: 0,
          explain_zh: 'walk someone through something 是“一步步讲给某人听”。',
        },
        {
          quote: "it's not really up to me", question_zh: '对方说 "it\'s not really up to me" 是什么意思？',
          options_zh: ['他不同意你', '这件事不由他决定', '他现在没空'], answer: 1,
          explain_zh: 'up to someone 表示“由某人决定”，not up to me 就是“我做不了主”。',
        },
      ],
      next_focus_zh: '表达不同意之前，先用一句话承认对方的立场。',
      recap_en: 'You told your manager the testing was not finished and suggested shipping a smaller version first. She agreed to take it to the client.',
    };
    if (last.includes('This is a retry of the same scenario')) {
      out.progress = {
        summary_zh: '这次一开口就先承认了对方的立场，语气好了很多；冠词问题还在。',
        fixed: [{ before: before.length ? before[0] : '', after: lines.length ? lines[0][1] : '', note_zh: '先缓冲再提异议，更容易被接受。' }],
        still: [{ issue_zh: '可数名词前漏冠词', example: lines.length ? lines[lines.length - 1][1] : '' }],
      };
    }
    return json(out);
  }
  if (task === 'review_check') {
    const ans = /Learner's answer: "(.*)"/.exec(last);
    const ref = /Reference: "(.*?)"/.exec(last) || /Target expression: "(.*?)"/.exec(last);
    const a = stripChars((ans ? ans[1] : '').toLowerCase(), ' .!?');
    const r = stripChars((ref ? ref[1] : '').toLowerCase(), ' .!?');
    const verdict = a && (a === r || a.includes(r)) ? 'correct' : (a ? 'close' : 'wrong');
    return json({ verdict, feedback_zh: '演示模式：配置 API 后会给出真实批改。', better: ref ? ref[1] : '' });
  }
  if (task === 'translate') {
    return json({ zh: '（演示）好的，明白了。你能再详细说说吗？', note_zh: 'walk me through 是“给我讲讲、带我过一遍”的意思。' });
  }
  if (task === 'lookup') {
    const m = /Word or phrase: (.*)/.exec(last);
    const w = m ? m[1].trim() : '';
    return json({
      headword: w.toLowerCase(), ipa: '/demo/', pos: 'verb', meaning_zh: `（演示）“${w}”在这句里的意思。接入模型后会结合上下文解释。`,
      usage_zh: '演示模式下的示例用法。',
      example: `He used “${w.toLowerCase()}” naturally in the conversation.`,
      example_zh: `他在对话里自然地用了“${w}”。`,
    });
  }
  if (task === 'theme') {
    return json({
      name_zh: '暖沙纸页', description_zh: '低饱和暖色纸张，适合长时间阅读与对话。',
      colors: {
        paper: '#F6F0E6', sheet: '#FFFDF8', ink: '#2B2721', muted: '#7D7568',
        accent: '#8B5E3C', rule: '#E4D9C8', gold: '#A87945', wrong: '#A6523C', right: '#55745A',
      },
    });
  }
  if (task === 'series') return json(SERIES);
  if (task === 'episode') {
    const m = /The learner talks with (\w+)/.exec(last);
    const name = m ? m[1] : 'Dana';
    const sc = SCENARIOS.find(x => x.partner.name === name) ?? SCENARIOS[0];
    return json({ scenarios: [sc] });
  }
  if (task === 'grammar_lesson') return json(GRAMMAR_LESSON);
  if (task === 'grammar_drill') {
    const keys = findAll(/(\w+) = /g, last).map(m => m[1]);
    const items = GRAMMAR_ITEMS.map((item, n) => ({ ...item, topic: keys.length ? keys[n % keys.length] : 'present_perfect' }));
    return json({ story: { title_zh: '忙乱的周一', setup_zh: '你在一家科技公司工作。这个周一，客户、同事和经理轮番找你，你得用英文一一应对。' }, items });
  }
  if (task === 'grammar_check') {
    const ans = /Learner's answer: "(.*)"/.exec(last);
    const refsMatch = /Reference answers: (\[.*\])/.exec(last);
    const a = stripChars((ans ? ans[1] : '').toLowerCase(), ' .!?');
    const refs = refsMatch ? JSON.parse(refsMatch[1]) : [''];
    const verdict = refs.some(r => a === stripChars(r.toLowerCase(), ' .!?')) ? 'correct'
      : (['have', 'has'].some(w => a.includes(w)) ? 'close' : 'wrong');
    return json({ verdict, feedback_zh: '演示模式：配置模型后会给出逐词批改。', better: refs[0] });
  }
  return 'OK';
}
