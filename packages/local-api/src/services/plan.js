/** Deterministic 10/20/30-minute daily plan (mirror of services/plan.py). */
import * as grammarContent from '../content/grammar.js';
import { ApiError } from '../core/errors.js';
import { int } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { now, today } from '../core/time.js';
import * as grammarService from './grammar.js';
import { scenarioRow } from './catalog.js';

export const PLAN_MINUTES = [10, 20, 30];
const toInt = (value, fallback = 0) => { try { return int(value); } catch { return fallback; } };
const scenarioMinutes = s => Math.max(4, Math.min(12, toInt(s.minutes ?? null, 8)));

async function reviewCounts(db) {
  const row = await db.get(
    `SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN reps=0 THEN 1 ELSE 0 END), 0) AS new_due
     FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?`, [now()],
  );
  const total = toInt(row ? row.total : 0);
  const newDue = Math.min(total, toInt(row ? row.new_due : 0));
  return [total, newDue, Math.max(0, total - newDue)];
}

async function scenarioChoices(db) {
  const day = today();
  const scenarios = (await db.all(
    'SELECT * FROM scenarios WHERE day=? AND series_id IS NULL AND challenge IS NULL ORDER BY custom, id', [day],
  )).map(scenarioRow);
  const conversations = new Map();
  for (const row of await db.all('SELECT id, scenario_id, status FROM conversations WHERE day=? ORDER BY id', [day])) {
    conversations.set(row.scenario_id, { id: row.id, status: row.status });
  }
  for (const s of scenarios) s.conversation = conversations.get(s.id) ?? null;
  return scenarios;
}

async function grammarChoice(db) {
  const studying = await grammarService.studyingTopics(db);
  const recommended = await grammarService.recommendedTopics(db);
  const keys = [...studying, ...recommended.filter(k => !studying.includes(k))];
  if (!keys.length) return null;
  const key = keys[0];
  const topic = grammarContent.TOPIC[key];
  if (!topic) return null;
  return { key, title_zh: topic.title_zh || key, title_en: topic.title_en || '', reason: studying.includes(key) ? 'studying' : 'errors' };
}

const statusOf = s => (s.conversation || {}).status;

function pickMain(scenarios) {
  if (!scenarios.length) return null;
  return scenarios.find(s => statusOf(s) === 'active')
    ?? scenarios.find(s => !s.conversation)
    ?? scenarios.find(s => statusOf(s) !== 'done')
    ?? scenarios[0];
}

const block = (kind, minutes, title, detail, href, meta = null) => ({ kind, minutes: int(minutes), title, detail, href, meta: meta || {} });
const titleOf = s => s.title_zh || s.title;

export async function buildPlan(minutes = 20) {
  minutes = toInt(minutes, 20);
  if (!PLAN_MINUTES.includes(minutes)) throw new ApiError('minutes 必须是 10 / 20 / 30', 400);
  const db = rt.db;
  const [reviewDue, newDue, reviewOnlyDue] = await reviewCounts(db);
  const scenarios = await scenarioChoices(db);
  const grammar = await grammarChoice(db);
  const main = pickMain(scenarios);
  const second = scenarios.find(i => (!main || i.id !== main.id) && statusOf(i) !== 'done')
    ?? scenarios.find(i => !main || i.id !== main.id) ?? null;
  let remaining = minutes;
  const blocks = [];

  if (remaining >= 4) {
    const href = main ? `#today/${main.id}` : '#today';
    const detail = main ? `今天的主场景是「${titleOf(main)}」，先看一眼目标和完成标准。` : '先看一眼今天的任务，再决定从哪一块开始。';
    blocks.push(block('warmup', 1, '开场：确认今天的目标', detail, href, { scenario_id: main ? main.id : null }));
    remaining -= 1;
  }

  if (reviewDue > 0 && remaining >= 5) {
    const base = { 10: 3, 20: 5, 30: 7 }[minutes];
    let reviewMinutes = Math.min(base, Math.max(2, remaining - 4));
    reviewMinutes = Math.min(reviewMinutes, reviewDue);
    if (reviewMinutes >= 1) {
      const count = Math.min(reviewDue, Math.max(1, reviewMinutes * 2));
      const newCount = Math.min(newDue, count);
      const reviewCount = Math.max(0, count - newCount);
      const meta = { due: reviewDue, new_due: newDue, review_due: reviewOnlyDue, count, new_count: newCount, review_count: reviewCount };
      const detail = newCount ? `先做 ${count} 张，其中新卡 ${newCount} 张、到期复习 ${reviewCount} 张。` : `先做 ${count} 张到期复习，把快忘掉的表达重新说一遍。`;
      blocks.push(block('review', reviewMinutes, `复习 ${count} 张卡`, detail, '#review', meta));
      remaining -= reviewMinutes;
    }
  }

  if (main) {
    let mainMinutes = Math.min(scenarioMinutes(main), Math.max(4, remaining));
    mainMinutes = Math.max(1, Math.min(mainMinutes, remaining));
    const status = statusOf(main) ?? null;
    let title;
    let detail;
    if (status === 'active') {
      title = `继续：${titleOf(main)}`;
      detail = '接着上次的对话说完，不需要重新开场。';
    } else if (status === 'done') {
      title = `再练一次：${titleOf(main)}`;
      detail = '已经复盘过，这次换一个更自然或更有说服力的说法。';
    } else {
      title = `主场景：${titleOf(main)}`;
      detail = main.goal_zh || '完成这场对话的目标。';
    }
    blocks.push(block('scene', mainMinutes, title, detail, `#today/${main.id}`, { scenario_id: main.id, status, difficulty: main.difficulty ?? null }));
    remaining -= mainMinutes;
  }

  if (grammar && remaining >= 4) {
    const grammarMinutes = Math.min(minutes >= 20 ? 5 : 4, remaining);
    const detail = grammar.reason === 'studying' ? '正在学的专题，再用一组短练习巩固一下。' : '最近对话里这类错误最多，练完马上用进主场景。';
    blocks.push(block('grammar', grammarMinutes, `语法：${grammar.title_zh}`, detail, `#topic/${grammar.key}`, grammar));
    remaining -= grammarMinutes;
  }

  if (remaining >= 4) {
    const extra = Math.min(remaining, 10);
    if (second) {
      blocks.push(block('extra', extra, `加练：${titleOf(second)}`, '还有余力就换一个场景，把今天学到的表达再用一次。', `#today/${second.id}`, { scenario_id: second.id, difficulty: second.difficulty ?? null }));
    } else if (reviewDue > 0) {
      blocks.push(block('extra', extra, '再复习一轮', '把今天已经复习过的卡再快速过一遍，重点看还不熟的。', '#review'));
    } else if (grammar) {
      blocks.push(block('extra', extra, '语法加练', '用一组混合练习把今天的语法点再走一遍。', '#grammar/mix'));
    } else {
      blocks.push(block('extra', extra, '轻松回顾', '翻一翻最近的记录，挑一句想说得更好的话。', '#history'));
    }
    remaining -= extra;
  }

  const total = blocks.reduce((n, b) => n + b.minutes, 0);
  const labels = { warmup: '开场', review: '复习', scene: '主场景', grammar: '语法', extra: '加练' };
  const outline = blocks.map(b => `${labels[b.kind]} ${b.minutes} 分钟`).join(' → ');
  const summary = outline ? `${minutes} 分钟计划：${outline}。` : `${minutes} 分钟计划：先看一下今天的任务。`;
  const nextBlock = blocks.find(b => ['review', 'scene', 'grammar', 'extra'].includes(b.kind)) ?? (blocks[0] ?? null);
  return {
    minutes, total_minutes: total, remaining_minutes: Math.max(0, minutes - total), summary_zh: summary,
    blocks, review_due: reviewDue, new_due: newDue, grammar, next: nextBlock,
  };
}
