/** Story series, episodes and challenges (mirror of services/series.py). */
import * as prompts from '../content/prompts.js';
import * as story from '../content/story.js';
import { ApiError } from '../core/errors.js';
import { slice, truthy } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { now, today } from '../core/time.js';
import * as llm from '../providers/llm.js';
import { getScenario, newConversation, scenarioRow, weakTypes } from './catalog.js';

export const UNLOCK_MIN_DIFFICULTY = 2;
export const UNLOCK_MIN_TASK = 70;

export async function seriesRow(db, sid) {
  const row = await db.get('SELECT * FROM series WHERE id=?', [sid]);
  if (!row) throw new ApiError('连续剧不存在', 404);
  const data = JSON.parse(row.data);
  Object.assign(data, { id: row.id, status: row.status, created_at: row.created_at });
  const eps = new Map();
  for (const r of await db.all('SELECT * FROM scenarios WHERE series_id=? ORDER BY episode_no, id', [sid])) eps.set(r.episode_no, scenarioRow(r));
  const recaps = [];
  for (const ep of data.episodes) {
    const sc = eps.get(ep.no);
    ep.scenario_id = sc ? sc.id : null;
    ep.conversation = null;
    if (sc) {
      const conv = await db.get(
        `SELECT c.id, c.status, d.data FROM conversations c LEFT JOIN debriefs d ON d.conversation_id=c.id
         WHERE c.scenario_id=? ORDER BY (c.status='done') DESC, c.id DESC LIMIT 1`, [sc.id],
      );
      if (conv) {
        const deb = conv.data ? JSON.parse(conv.data) : null;
        ep.conversation = { id: conv.id, status: conv.status, scores: deb ? deb.scores : null };
        if (deb && truthy(deb.recap_en)) recaps.push([ep.no, deb.recap_en]);
      }
    }
    ep.state = ep.conversation && ep.conversation.status === 'done' ? 'done' : (sc ? 'current' : 'locked');
  }
  const done = data.episodes.filter(e => e.state === 'done').length;
  const nxt = data.episodes.find(e => e.state !== 'done') ?? null;
  if (nxt && nxt.state === 'locked') nxt.state = 'next';
  Object.assign(data, { done, next: nxt ? nxt.no : null, recaps });
  return data;
}

export async function activeSeries(db) {
  const row = await db.get("SELECT id FROM series WHERE status='active' ORDER BY id DESC LIMIT 1");
  return row ? seriesRow(db, row.id) : null;
}

export async function goodConversations(db) {
  const passed = new Set();
  for (const r of await db.all(
    `SELECT c.scenario_id, d.data FROM debriefs d JOIN conversations c ON c.id=d.conversation_id
     JOIN scenarios s ON s.id=c.scenario_id WHERE s.challenge IS NULL AND COALESCE(c.difficulty, 2)>=?`, [UNLOCK_MIN_DIFFICULTY],
  )) {
    if (JSON.parse(r.data).scores.task >= UNLOCK_MIN_TASK) passed.add(r.scenario_id);
  }
  return passed.size;
}

export async function challenges(db) {
  const good = await goodConversations(db);
  const out = [];
  for (const [key, title, , need] of story.CHALLENGES) {
    let best = null;
    for (const r of await db.all(
      `SELECT d.data FROM scenarios s JOIN conversations c ON c.scenario_id=s.id
       JOIN debriefs d ON d.conversation_id=c.id WHERE s.challenge=?`, [key],
    )) {
      const score = JSON.parse(r.data).scores.task;
      best = best === null ? score : Math.max(best, score);
    }
    out.push({
      key, title_zh: title, need, unlocked: good >= need, remaining: Math.max(0, need - good), best,
      cleared: best !== null && best >= 70,
    });
  }
  return out;
}

function requiredText(value, name, limit) {
  if (typeof value !== 'string') throw new ApiError(`${name} 必须是文本`);
  const v = value.trim();
  if (!v) throw new ApiError(`${name} 不能为空`);
  return slice(v, 0, limit);
}

export async function create(cfg, premiseKey = null, premise = null) {
  const found = story.PREMISES.find(([k]) => k === premiseKey)?.[2] ?? null;
  premise = found || requiredText(premise, 'premise', 600);
  const raw = await llm.completeJson(cfg, story.seriesMessages(cfg.profile, cfg.level, premise), {
    temperature: 0.9, task: 'series', model: cfg.analysis_model || null, timeout: 240,
  });
  let bible;
  try { bible = story.cleanSeries(raw); } catch { throw new ApiError('模型没有返回完整的剧集设定，请重试。', 502); }
  return rt.db.tx(async db => {
    await db.run("UPDATE series SET status='archived' WHERE status='active'");
    const cur = await db.run('INSERT INTO series(data, created_at) VALUES (?,?)', [JSON.stringify(bible), now()]);
    return seriesRow(db, cur.lastId);
  });
}

export async function nextEpisode(cfg, sid) {
  const ser = await seriesRow(rt.db, sid);
  if (!ser.next) throw new ApiError('这一季已经全部完成。');
  const ep = ser.episodes.find(e => e.no === ser.next);
  if (ep.scenario_id) return { scenario_id: ep.scenario_id };
  const weak = await weakTypes(rt.db);
  const raw = await llm.completeJson(cfg, story.episodeMessages(ser, ep, ser.recaps, cfg.level, weak), { temperature: 0.8, task: 'episode' });
  const sc = (Array.isArray(raw.scenarios) ? raw.scenarios : []).map(prompts.cleanScenario).find(Boolean) ?? null;
  if (!sc) throw new ApiError('这一集没有生成出来，请重试。', 502);
  const member = story.castMember(ser, ep.partner);
  for (const k of ['name', 'gender', 'role', 'persona_zh', 'voice']) if (truthy(member[k])) sc.partner[k] = member[k];
  sc.category = ep.category;
  sc.memory = ser.recaps.map(([, r]) => r);
  sc.episode = { no: ep.no, title_zh: ep.title_zh, series_title_zh: ser.title_zh };
  const cur = await rt.db.run(
    'INSERT INTO scenarios(day, category, data, custom, created_at, series_id, episode_no) VALUES (?,?,?,0,?,?,?)',
    [today(), sc.category, JSON.stringify(sc), now(), sid, ep.no],
  );
  return { scenario_id: cur.lastId };
}

export async function startChallenge(cfg, key) {
  const { generateScenarios } = await import('./scenarios.js');
  const challenge = story.CHALLENGES.find(c => c[0] === key);
  if (!challenge) throw new ApiError('挑战不存在', 404);
  if ((await goodConversations(rt.db)) < challenge[3]) {
    throw new ApiError(`还没解锁：需要完成 ${challenge[3]} 场任务分 70 以上的对话。`);
  }
  const [sid] = await generateScenarios(cfg, { custom: story.challengeRequest(challenge[2]), challenge: challenge[0] });
  return rt.db.tx(async db => ({ id: await newConversation(db, await getScenario(db, sid), 3) }));
}
