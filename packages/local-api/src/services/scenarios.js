/** Daily/custom scenario generation and background jobs (mirror of services/scenarios.py). */
import * as grammar from '../content/grammar.js';
import * as prompts from '../content/prompts.js';
import { ApiError } from '../core/errors.js';
import { compare, int, intOr, str } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { now, secondsBetween, today, tryDateTime } from '../core/time.js';
import * as llm from '../providers/llm.js';
import { LOCAL_USER } from '../core/config.js';
import { weakTypes } from './catalog.js';
import { studyingTopics } from './grammar.js';
import * as learner from './learner.js';

export const RECOVERY_MESSAGE = '服务重启，生成任务已中断，请重新生成';
export const RECOVERY_ERROR = '服务重启中断';
export const STAGE_SEQUENCE = [['profile', '准备'], ['generating', '生成中'], ['validating', '校验'], ['saving', '保存'], ['done', '完成']];
const STAGE_KEYS = new Set(STAGE_SEQUENCE.map(([k]) => k));
const STAGE_INDEX = Object.fromEntries(STAGE_SEQUENCE.map(([k], i) => [k, i]));
const DB_FIELDS = {
  status: 'status', stage: 'stage', progress: 'progress', message: 'message', error: 'error',
  created: 'created_at', updated: 'updated_at', finished: 'finished_at', created_count: 'created_count',
  replace: 'replace_requested', result: 'result',
};
const JOBS = new Map();
let generating = false;
const UID = LOCAL_USER.id;

async function generateBatch(cfg, weak, avoid, work, life, custom = null, learnerProfile = null, usage = null) {
  const msgs = prompts.scenarioMessages(cfg.profile, cfg.level ?? 'B1', work, life, weak, avoid, custom, learnerProfile);
  const raw = await llm.completeJson(cfg, msgs, { temperature: 0.9, task: custom ? 'scenario_custom' : 'scenarios', usage });
  return (Array.isArray(raw.scenarios) ? raw.scenarios : []).map(prompts.cleanScenario).filter(Boolean);
}

export async function generateScenarios(cfg, { custom = null, replace = false, challenge = null, progress = null, usage = null } = {}) {
  const report = progress || (() => {});
  if (generating) throw new ApiError('正在生成中，请稍候', 409);
  generating = true;
  try {
    await report(8, '正在读取你的学习记录');
    const db = rt.db;
    const day = today();
    const avoid = (await db.all('SELECT data FROM scenarios ORDER BY id DESC LIMIT 40')).map(r => JSON.parse(r.data).title);
    const weak = await weakTypes(db);
    const exploring = (await studyingTopics(db)).slice(0, 3)
      .map(k => `${grammar.TOPIC[k].title_en} (${grammar.TOPIC[k].title_zh})`);
    if (exploring.length) {
      weak.push('topics the learner is currently studying, give them natural chances to use these: ' + exploring.join('; '));
    }
    await report(12, '正在整理你的学习画像');
    const learnerProfile = await learner.buildProfile(db, cfg);
    const work = int(cfg.daily_work ?? 3);
    const life = int(cfg.daily_life ?? 3);
    let scenarios = [];
    if (!custom && !challenge && work > 0 && life > 0) {
      await report(18, '正在同时编排工作场景和生活场景（模型生成中，请稍候）');
      try {
        const parts = await Promise.all([
          generateBatch(cfg, weak, avoid, work, 0, null, learnerProfile, usage),
          generateBatch(cfg, weak, avoid, 0, life, null, learnerProfile, usage),
        ]);
        scenarios = parts.flat();
      } catch {
        scenarios = []; // some providers dislike two simultaneous requests; fall back to one call
      }
      if (scenarios.length) await report(45, '并行生成完成，正在整理场景');
    }
    if (!scenarios.length) {
      await report(22, '正在编排今天的场景（模型生成中，请稍候）');
      scenarios = await generateBatch(cfg, weak, avoid, work, life, custom, learnerProfile, usage);
      await report(45, '场景草稿已生成，正在整理');
    }
    const seen = new Set();
    scenarios = scenarios.filter(s => {
      const key = str(s.title ?? '').toLowerCase();
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    await report(72, '正在检查场景是否符合你的水平');
    if (!scenarios.length) throw new ApiError('模型没有返回可用的场景，请重试。', 502);
    await report(84, '正在保存场景');
    const ids = await rt.db.tx(async tx => {
      if (replace && !custom) {
        await tx.run(
          `DELETE FROM scenarios WHERE day=? AND custom=0 AND series_id IS NULL
           AND challenge IS NULL AND id NOT IN (SELECT scenario_id FROM conversations)`, [day],
        );
      }
      const out = [];
      for (const s of scenarios) {
        if (challenge) s.difficulty = 3;
        const cur = await tx.run(
          'INSERT INTO scenarios(day, category, data, custom, created_at, challenge) VALUES (?,?,?,?,?,?)',
          [day, s.category, JSON.stringify(s), custom && !challenge ? 1 : 0, now(), challenge],
        );
        out.push(cur.lastId);
      }
      return out;
    });
    await report(100, '今天的场景准备好了');
    return ids;
  } finally {
    generating = false;
  }
}

export function stageKeyForProgress(progress) {
  const p = Math.max(0, Math.min(100, intOr(progress || 0, 0)));
  if (p < 18) return 'profile';
  if (p < 72) return 'generating';
  if (p < 84) return 'validating';
  if (p < 100) return 'saving';
  return 'done';
}

function rowToJob(row) {
  if (!row) return null;
  return {
    id: row.id, user_id: row.user_id, status: row.status, stage: row.stage, progress: row.progress,
    message: row.message, error: row.error, created: row.created_at, updated: row.updated_at,
    finished: row.finished_at, created_count: row.created_count, replace: Boolean(row.replace_requested), result: row.result,
  };
}

async function patchJob(jobId, fields) {
  if (!('updated' in fields)) fields.updated = now();
  const job = JOBS.get(jobId);
  if (job) Object.assign(job, fields);
  const sets = [];
  const args = [];
  for (const [key, value] of Object.entries(fields)) {
    const column = DB_FIELDS[key];
    if (column) { sets.push(`${column}=?`); args.push(typeof value === 'boolean' ? (value ? 1 : 0) : value); }
  }
  if (!sets.length) return;
  args.push(jobId);
  try { await rt.db.run(`UPDATE generation_jobs SET ${sets.join(', ')} WHERE id=?`, args); } catch { /* ignore */ }
}

function elapsedSeconds(job) {
  const start = job.created;
  if (!start || !tryDateTime(start)) return 0;
  const end = job.finished && tryDateTime(job.finished) ? job.finished : now();
  return Math.max(0, Math.trunc(secondsBetween(start, end)));
}

function stagesFor(job) {
  const status = job.status || 'queued';
  const progress = intOr(job.progress || 0, 0);
  const stage = job.stage || '';
  let index;
  if (status === 'done') index = STAGE_SEQUENCE.length;
  else if (stage in STAGE_INDEX) index = STAGE_INDEX[stage];
  else index = STAGE_INDEX[stageKeyForProgress(progress)] ?? 0;
  return STAGE_SEQUENCE.map(([key, label], i) => ({ key, label, state: i < index ? 'done' : (i === index ? 'active' : 'pending') }));
}

export function jobView(job) {
  const status = job.status || 'queued';
  const progress = Math.max(0, Math.min(100, intOr(job.progress || 0, 0)));
  let stage = job.stage;
  if (!STAGE_KEYS.has(stage)) stage = stageKeyForProgress(progress);
  if (status === 'done') stage = 'done';
  return {
    id: job.id ?? null, status, stage, progress, message: job.message ?? null, error: job.error ?? null,
    created: job.created ?? null, finished: job.finished ?? null, created_count: intOr(job.created_count || 0, 0),
    elapsed_seconds: elapsedSeconds(job), stages: stagesFor(job),
  };
}

const sortKey = job => [job.updated || job.created || '', job.created || ''];
const newest = jobs => jobs.reduce((a, b) => (compare(sortKey(b), sortKey(a)) > 0 ? b : a));

export async function findGenerationJob(jobId) {
  const cached = JOBS.get(jobId);
  if (cached && cached.user_id === UID) return jobView(cached);
  const row = await rt.db.get('SELECT * FROM generation_jobs WHERE id=?', [jobId]).catch(() => null);
  const job = rowToJob(row);
  if (!job || job.user_id !== UID) return null;
  JOBS.set(job.id, job);
  return jobView(job);
}

export async function findActiveGenerationJob() {
  const active = [...JOBS.values()].filter(j => j.user_id === UID && ['queued', 'running'].includes(j.status));
  if (active.length) return jobView(newest(active));
  const row = await rt.db.get(
    `SELECT * FROM generation_jobs WHERE user_id=?
     ORDER BY CASE WHEN status IN ('queued','running') THEN 0 ELSE 1 END, updated_at DESC, created_at DESC LIMIT 1`, [UID],
  ).catch(() => null);
  const job = rowToJob(row);
  if (job) {
    JOBS.set(job.id, job);
    return jobView(job);
  }
  const cached = [...JOBS.values()].filter(j => j.user_id === UID);
  return cached.length ? jobView(newest(cached)) : null;
}

function tokenHex(n) {
  const bytes = new Uint8Array(n);
  globalThis.crypto.getRandomValues(bytes);
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

export async function startGenerationJob(cfg, replace = false) {
  for (const job of JOBS.values()) {
    if (job.user_id === UID && ['queued', 'running'].includes(job.status)) return jobView(job);
  }
  const existing = rowToJob(await rt.db.get(
    `SELECT * FROM generation_jobs WHERE user_id=? AND status IN ('queued','running')
     ORDER BY updated_at DESC, created_at DESC LIMIT 1`, [UID],
  ).catch(() => null));
  if (existing) {
    JOBS.set(existing.id, existing);
    return jobView(existing);
  }
  const stamp = now();
  const jobId = tokenHex(8);
  const job = {
    id: jobId, user_id: UID, status: 'queued', stage: 'queued', progress: 0, message: '排队中', error: null,
    created: stamp, updated: stamp, finished: null, created_count: 0, replace: Boolean(replace), result: null,
  };
  JOBS.set(jobId, job);
  try {
    await rt.db.run(
      `INSERT INTO generation_jobs(id, user_id, status, stage, progress, message, error,
       created_at, updated_at, finished_at, created_count, replace_requested, result) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`,
      [job.id, UID, job.status, job.stage, job.progress, job.message, job.error, job.created, job.updated, job.finished,
        job.created_count, job.replace ? 1 : 0, job.result],
    );
  } catch { /* the in-memory job still runs */ }
  const view = jobView(job);
  job.running = runGenerationJob(jobId, cfg, Boolean(replace));
  return view;
}

async function runGenerationJob(jobId, cfg, replace) {
  try {
    await patchJob(jobId, { status: 'running', stage: 'profile', progress: 5, message: '正在准备生成场景' });
    const progress = async (pct, message) => {
      const p = Math.max(0, Math.min(100, int(pct)));
      await patchJob(jobId, { progress: p, message, stage: stageKeyForProgress(p) });
    };
    const ids = await generateScenarios(cfg, { replace, progress, usage: { jobId } });
    await patchJob(jobId, {
      status: 'done', stage: 'done', progress: 100, message: '今天的场景准备好了', finished: now(),
      created_count: ids.length, result: JSON.stringify(ids),
    });
  } catch (err) {
    await patchJob(jobId, { status: 'error', stage: 'error', message: '生成失败', error: String(err?.message ?? err), finished: now() });
  } finally {
    const cutoff = Date.now() - 3600 * 1000;
    for (const [key, job] of JOBS) {
      if (['done', 'error'].includes(job.status) && job.finished) {
        const t = tryDateTime(job.finished);
        if (t && t.getTime() < cutoff) JOBS.delete(key);
      }
    }
  }
}

/** Wait for a running job (tests). */
export async function settleJob(jobId) { await JOBS.get(jobId)?.running; }

/** Mark jobs left queued/running by a previous launch as interrupted. */
export async function recoverGenerationJobs() {
  const stamp = now();
  let changed = 0;
  try {
    const cur = await rt.db.run(
      `UPDATE generation_jobs SET status='error', stage='error', message=?, error=?, updated_at=?, finished_at=?
       WHERE status IN ('queued','running')`, [RECOVERY_MESSAGE, RECOVERY_ERROR, stamp, stamp],
    );
    changed = cur.changes || 0;
  } catch { /* ignore */ }
  JOBS.clear();
  return changed;
}
