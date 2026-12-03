/** Explainable learner profile (mirror of services/learner.py). */
import * as grammarContent from '../content/grammar.js';
import { ERROR_TYPES } from '../content/prompts.js';
import { float, isDict, round, slice, sorted, str, truthy } from '../core/py.js';
import { addDays, now, today } from '../core/time.js';
import * as grammarService from './grammar.js';
import { transferStats } from './stats/transfer.js';

export const DIFFICULTY_LABEL = { 1: '轻松', 2: '适中', 3: '有压力' };
export const FUNCTIONS = [
  ['request', '提出请求', 'request', ['request', 'ask for', 'asking']],
  ['refuse', '拒绝', 'refusing', ['refus', 'declin', 'say no', 'push back']],
  ['complain', '投诉 / 抱怨', 'complaining', ['complain', 'complaint']],
  ['negotiate', '协商', 'negotiating', ['negotiat', 'deadline', 'bargain']],
  ['clarify', '澄清', 'clarifying', ['clarif', 'confirm understanding', 'what do you mean']],
  ['apologise', '道歉', 'apologising', ['apolog', 'sorry']],
  ['persuade', '说服', 'persuading', ['persuad', 'convince']],
  ['small_talk', '闲聊', 'small talk', ['small talk', 'chat', 'party', 'networking']],
  ['feedback', '给反馈', 'giving feedback', ['feedback', 'critique', 'review']],
  ['misunderstanding', '处理误会', 'handling a misunderstanding', ['misunderstand', 'miscommunication', 'wrong']],
];

function parseJson(value, fallback) {
  try {
    const parsed = JSON.parse(value || '');
    return isDict(fallback) ? (isDict(parsed) ? parsed : fallback) : parsed;
  } catch {
    return fallback;
  }
}

async function functionCounts(db) {
  const since = addDays(today(), -30);
  const counts = Object.fromEntries(FUNCTIONS.map(([k]) => [k, 0]));
  const labels = {};
  for (const row of await db.all('SELECT data FROM scenarios WHERE created_at>=? AND custom=0 ORDER BY id DESC LIMIT 80', [since])) {
    const data = parseJson(row.data, {});
    const functions = Array.isArray(data.functions) ? data.functions : [];
    const functionsZh = Array.isArray(data.functions_zh) ? data.functions_zh : [];
    functions.forEach((value, index) => {
      const t = str(value || '').toLowerCase();
      if (!t) return;
      const label = index < functionsZh.length ? str(functionsZh[index] || '') : '';
      for (const [key, defaultLabel, , words] of FUNCTIONS) {
        if (words.some(w => t.includes(w))) {
          counts[key] += 1;
          labels[key] = label || defaultLabel;
          break;
        }
      }
    });
  }
  const details = FUNCTIONS.map(([key, defaultLabel, defaultEn]) => ({ key, label: labels[key] ?? defaultLabel, label_en: defaultEn, count: counts[key] }));
  const recent = sorted(details.filter(i => i.count), i => [-i.count, i.key]);
  const uncovered = details.filter(i => !i.count);
  const rotation = sorted(details, i => [i.count, i.key]);
  return [recent.slice(0, 5), (uncovered.length ? uncovered : rotation).slice(0, 3)];
}

async function recentScores(db, limit = 5) {
  const rows = await db.all(
    `SELECT d.data FROM debriefs d JOIN conversations c ON c.id=d.conversation_id
     ORDER BY d.created_at DESC, d.id DESC LIMIT ?`, [limit],
  );
  const values = { task: [], grammar: [], naturalness: [], tone: [] };
  let sessions = 0;
  for (const row of rows) {
    const data = parseJson(row.data, {});
    const scores = isDict(data.scores) ? data.scores : {};
    let scored = false;
    for (const key of Object.keys(values)) {
      try {
        const v = scores[key];
        if (v === null || v === undefined) throw new Error('missing');
        values[key].push(float(v));
        scored = true;
      } catch { /* not a number */ }
    }
    sessions += scored ? 1 : 0;
  }
  const averages = Object.fromEntries(Object.entries(values).map(([k, items]) => [k, items.length ? round(items.reduce((a, b) => a + b, 0) / items.length, 1) : null]));
  return [sessions ? averages : null, sessions];
}

function difficultyFor(level, scores) {
  const base = { A2: 1, B1: 1, B2: 2, C1: 3 }[level] ?? 2;
  const task = isDict(scores) ? scores.task : null;
  if (task === null || task === undefined) return base;
  if (task < 60) return Math.max(1, base - 1);
  if (task >= 85) return Math.min(3, base + 1);
  return base;
}

function profileSummary(profile, level) {
  const parts = [level];
  for (const key of ['name', 'job', 'city']) if (profile[key]) parts.push(profile[key]);
  if (profile.goals) parts.push('目标：' + profile.goals);
  if (profile.interests) parts.push('兴趣：' + profile.interests);
  return slice(parts.join(' · '), 0, 200);
}

const pct0 = v => `${round(v * 100)}%`;

export async function buildProfile(db, cfg) {
  const level = cfg.level ?? 'B1';
  const raw = isDict(cfg.profile) ? cfg.profile : {};
  const profile = Object.fromEntries(['name', 'job', 'city', 'goals', 'interests'].map(k => [k, slice(str(raw[k] || ''), 0, 120)]));
  const transfer = await transferStats(db);
  const errorCounts = new Map();
  for (const row of await db.all(
    `SELECT error_type, COUNT(*) n FROM items
     WHERE kind='mistake' AND deleted=0 AND created_at>=? AND error_type IS NOT NULL AND error_type<>''
     GROUP BY error_type ORDER BY n DESC LIMIT 6`, [addDays(today(), -30)],
  )) errorCounts.set(row.error_type, row.n);
  const transferByType = new Map((transfer.by_type || []).map(row => [row.type, row]));
  let focusTypes = [];
  for (const [errorType, count] of errorCounts) {
    const info = transferByType.get(errorType) || {};
    focusTypes.push({
      type: errorType, label: ERROR_TYPES[errorType] ?? errorType, count,
      recurrence_rate: info.rate ?? 0, appearances: info.appearances ?? 0, status: info.status ?? 'observing',
    });
  }
  focusTypes = sorted(focusTypes, i => [-i.count, -i.recurrence_rate, i.type]).slice(0, 3);

  const [recentFunctions, gapFunctions] = await functionCounts(db);
  const gapLabels = [...new Set(gapFunctions.map(i => i.label))];
  const studying = await grammarService.studyingTopics(db);
  const recommended = await grammarService.recommendedTopics(db);
  let grammarFocus = [];
  for (const [key, reason] of [...studying.slice(0, 2).map(k => [k, 'studying']), ...recommended.slice(0, 2).map(k => [k, 'errors'])]) {
    const topic = grammarContent.TOPIC[key];
    if (topic && grammarFocus.every(i => i.key !== key)) {
      grammarFocus.push({ key, title_zh: topic.title_zh, title_en: topic.title_en, reason });
    }
  }
  grammarFocus = grammarFocus.slice(0, 2);
  const [scores, recentSessionCount] = await recentScores(db);
  const difficulty = difficultyFor(level, scores);
  const due = await db.value('SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?', [now()]);

  const summaryParts = [];
  if (focusTypes.length) summaryParts.push('最近最需要盯住的是' + focusTypes.slice(0, 2).map(i => i.label).join('、'));
  if (gapLabels.length) summaryParts.push('接下来会补练' + gapLabels.slice(0, 2).join('、'));
  if (due) summaryParts.push(`有 ${due} 条复习到期，先热身再练新场景`);
  summaryParts.push(`建议难度：${DIFFICULTY_LABEL[difficulty]}`);

  const reasons = [];
  if (focusTypes.length) {
    const top = focusTypes[0];
    const recurrence = typeof top.recurrence_rate === 'number' ? `，复发率 ${pct0(top.recurrence_rate)}` : '';
    reasons.push(`最近 30 天「${top.label}」出现 ${top.count} 次${recurrence}，新场景会创造自然使用的机会`);
  }
  if (gapLabels.length) reasons.push('最近没有覆盖到的沟通功能：' + gapLabels.join('、'));
  if (scores && scores.task !== null && scores.task !== undefined) {
    reasons.push(`最近 ${recentSessionCount} 场任务分均值 ${round(scores.task)}，因此推荐${DIFFICULTY_LABEL[difficulty]}难度`);
  }
  if (grammarFocus.length) reasons.push('语法编排会照顾：' + grammarFocus.map(i => i.title_zh).join('、'));
  if (due) reasons.push(`今天有 ${due} 条复习到期，先复习再练新场景`);
  if (!reasons.length) reasons.push('练习记录还少，先用多样化的场景建立基线');

  return {
    level, profile, profile_summary_zh: profileSummary(profile, level), focus_types: focusTypes,
    recent_functions: recentFunctions, gap_functions: gapLabels, gap_function_details: gapFunctions,
    grammar_focus: grammarFocus, recent_scores: scores, recent_average: scores,
    recent_session_count: recentSessionCount, recommended_difficulty: difficulty, review_due: Number(due || 0),
    summary_zh: summaryParts.join('；') + '。', reasons: reasons.slice(0, 4),
  };
}

