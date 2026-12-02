"""Daily/custom scenario generation and background job tracking."""
import contextvars
import json
import secrets
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from parley.content import grammar, prompts
from parley.core import config as core_config
from parley.core.context import current_user, gen_lock, set_user
from parley.core.errors import ApiError
from parley.db.connection import connect, init_db, now, today
from parley.providers import llm
from parley.services import learner
from parley.services.catalog import weak_types
from parley.services.grammar import studying_topics
from parley.services.usage import record_usage

GENERATION_JOBS = {}
GENERATION_JOBS_LOCK = threading.Lock()

RECOVERY_MESSAGE = '服务重启，生成任务已中断，请重新生成'
RECOVERY_ERROR = '服务重启中断'

STAGE_SEQUENCE = (
    ('profile', '准备'),
    ('generating', '生成中'),
    ('validating', '校验'),
    ('saving', '保存'),
    ('done', '完成'),
)
_STAGE_KEYS = {key for key, _ in STAGE_SEQUENCE}
_STAGE_INDEX = {key: i for i, (key, _) in enumerate(STAGE_SEQUENCE)}
_DB_FIELDS = {
    'status': 'status',
    'stage': 'stage',
    'progress': 'progress',
    'message': 'message',
    'error': 'error',
    'created': 'created_at',
    'updated': 'updated_at',
    'finished': 'finished_at',
    'created_count': 'created_count',
    'replace': 'replace_requested',
    'result': 'result',
}


def _generate_batch(cfg, weak, avoid, work, life, custom=None, learner_profile=None):
    msgs = prompts.scenario_messages(
        cfg['profile'], cfg.get('level', 'B1'), work, life, weak, avoid, custom,
        learner_profile=learner_profile,
    )
    raw = llm.complete_json(cfg, msgs, temperature=0.9, task='scenario_custom' if custom else 'scenarios')
    return [s for s in (prompts.clean_scenario(x) for x in raw.get('scenarios') or []) if s]


def generate_scenarios(cfg, custom=None, replace=False, challenge=None, progress=None):
    report = progress or (lambda *_: None)
    lock = gen_lock()
    if not lock.acquire(timeout=1):
        raise ApiError('正在生成中，请稍候', 409)
    try:
        report(8, '正在读取你的学习记录')
        with connect() as db:
            day = today().isoformat()
            avoid = [json.loads(r['data'])['title'] for r in db.execute(
                'SELECT data FROM scenarios ORDER BY id DESC LIMIT 40'
            )]

            weak = weak_types(db)
            exploring = [
                grammar.TOPIC[k]['title_en'] + ' (' + grammar.TOPIC[k]['title_zh'] + ')'
                for k in studying_topics(db)[:3]
            ]
            if exploring:
                weak.append(
                    'topics the learner is currently studying, give them natural chances to use these: '
                    + '; '.join(exploring)
                )
            report(12, '正在整理你的学习画像')
            learner_profile = learner.build_profile(db, cfg)
        work, life = int(cfg.get('daily_work', 3)), int(cfg.get('daily_life', 3))
        scenarios = []
        if not custom and not challenge and work > 0 and life > 0:
            report(18, '正在同时编排工作场景和生活场景（模型生成中，请稍候）')
            with ThreadPoolExecutor(max_workers=2) as pool:
                ctx = contextvars.copy_context()
                jobs = [
                    pool.submit(ctx.copy().run, _generate_batch, cfg, weak, avoid, work, 0,
                                None, learner_profile),
                    pool.submit(ctx.copy().run, _generate_batch, cfg, weak, avoid, 0, life,
                                None, learner_profile),
                ]
                try:
                    for job in jobs:
                        scenarios.extend(job.result())
                except Exception:
                    # Some providers dislike two simultaneous requests; fall back to one call.
                    scenarios = []
            if scenarios:
                report(45, '并行生成完成，正在整理场景')
        if not scenarios:
            report(22, '正在编排今天的场景（模型生成中，请稍候）')
            scenarios = _generate_batch(
                cfg, weak, avoid, work, life, custom, learner_profile=learner_profile
            )
            report(45, '场景草稿已生成，正在整理')
        seen = set()
        scenarios = [
            s for s in scenarios
            if not (s.get('title', '').lower() in seen or seen.add(s.get('title', '').lower()))
        ]
        report(72, '正在检查场景是否符合你的水平')
        if not scenarios:
            raise ApiError('模型没有返回可用的场景，请重试。', 502)
        report(84, '正在保存场景')
        with connect() as db:
            if replace and not custom:
                db.execute(
                    '''DELETE FROM scenarios WHERE day=? AND custom=0 AND series_id IS NULL
                       AND challenge IS NULL AND id NOT IN (SELECT scenario_id FROM conversations)''',
                    (day,),
                )
            ids = []
            for s in scenarios:
                if challenge:
                    s['difficulty'] = 3
                cur = db.execute(
                    '''INSERT INTO scenarios(day, category, data, custom, created_at, challenge)
                       VALUES (?,?,?,?,?,?)''',
                    (day, s['category'], json.dumps(s, ensure_ascii=False),
                     1 if custom and not challenge else 0, now(), challenge),
                )
                ids.append(cur.lastrowid)
        report(100, '今天的场景准备好了')
        return ids
    finally:
        lock.release()


def _stage_key_for_progress(progress):
    try:
        progress = max(0, min(100, int(progress or 0)))
    except (TypeError, ValueError):
        progress = 0
    if progress < 18:
        return 'profile'
    if progress < 72:
        return 'generating'
    if progress < 84:
        return 'validating'
    if progress < 100:
        return 'saving'
    return 'done'


def _row_to_job(row):
    if not row:
        return None
    return {
        'id': row['id'],
        'user_id': row['user_id'],
        'status': row['status'],
        'stage': row['stage'],
        'progress': row['progress'],
        'message': row['message'],
        'error': row['error'],
        'created': row['created_at'],
        'updated': row['updated_at'],
        'finished': row['finished_at'],
        'created_count': row['created_count'],
        'replace': bool(row['replace_requested']),
        'result': row['result'],
    }


def _fetch_job(job_id, uid=None):
    try:
        init_db()
        with connect() as db:
            row = db.execute('SELECT * FROM generation_jobs WHERE id=?', (job_id,)).fetchone()
    except sqlite3.Error:
        return None
    job = _row_to_job(row)
    if job and uid is not None and job['user_id'] != uid:
        return None
    return job


def _fetch_active_job(uid):
    try:
        init_db()
        with connect() as db:
            row = db.execute(
                '''SELECT * FROM generation_jobs
                   WHERE user_id=? AND status IN ('queued','running')
                   ORDER BY updated_at DESC, created_at DESC LIMIT 1''',
                (uid,),
            ).fetchone()
    except sqlite3.Error:
        return None
    return _row_to_job(row)


def _fetch_active_or_latest(uid):
    try:
        init_db()
        with connect() as db:
            row = db.execute(
                '''SELECT * FROM generation_jobs WHERE user_id=?
                   ORDER BY CASE WHEN status IN ('queued','running') THEN 0 ELSE 1 END,
                            updated_at DESC, created_at DESC LIMIT 1''',
                (uid,),
            ).fetchone()
    except sqlite3.Error:
        return None
    return _row_to_job(row)


def _insert_job(job):
    try:
        init_db()
        with connect() as db:
            db.execute(
                '''INSERT INTO generation_jobs(id, user_id, status, stage, progress, message, error,
                   created_at, updated_at, finished_at, created_count, replace_requested, result)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    job['id'], job['user_id'], job['status'], job['stage'], job['progress'],
                    job['message'], job['error'], job['created'], job['updated'], job['finished'],
                    job['created_count'], 1 if job['replace'] else 0, job['result'],
                ),
            )
    except sqlite3.Error:
        pass


def _patch_job(job_id, **fields):
    """Update the in-memory cache and the persisted row in one call."""
    fields.setdefault('updated', now())
    with GENERATION_JOBS_LOCK:
        job = GENERATION_JOBS.get(job_id)
        if job:
            job.update(fields)
    sets, args = [], []
    for key, value in fields.items():
        column = _DB_FIELDS.get(key)
        if column:
            sets.append(f'{column}=?')
            args.append(value)
    if not sets:
        return
    args.append(job_id)
    try:
        init_db()
        with connect() as db:
            db.execute(f'UPDATE generation_jobs SET {", ".join(sets)} WHERE id=?', args)
    except sqlite3.Error:
        pass


def _elapsed_seconds(job):
    start = job.get('created')
    if not start:
        return 0
    try:
        started = datetime.fromisoformat(start)
        finished = job.get('finished')
        ended = datetime.fromisoformat(finished) if finished else datetime.now()
        return max(0, int((ended - started).total_seconds()))
    except (TypeError, ValueError):
        return 0


def _stages_for(job):
    status = job.get('status') or 'queued'
    progress = int(job.get('progress') or 0)
    stage = job.get('stage') or ''
    if status == 'done':
        index = len(STAGE_SEQUENCE)
    elif stage in _STAGE_INDEX:
        index = _STAGE_INDEX[stage]
    else:
        index = _STAGE_INDEX.get(_stage_key_for_progress(progress), 0)
    out = []
    for i, (key, label) in enumerate(STAGE_SEQUENCE):
        if i < index:
            state = 'done'
        elif i == index:
            state = 'active'
        else:
            state = 'pending'
        out.append({'key': key, 'label': label, 'state': state})
    return out


def _job_view(job):
    status = job.get('status') or 'queued'
    progress = max(0, min(100, int(job.get('progress') or 0)))
    stage = job.get('stage')
    if stage not in _STAGE_KEYS:
        stage = _stage_key_for_progress(progress)
    if status == 'done':
        stage = 'done'
    return {
        'id': job.get('id'),
        'status': status,
        'stage': stage,
        'progress': progress,
        'message': job.get('message'),
        'error': job.get('error'),
        'created': job.get('created'),
        'finished': job.get('finished'),
        'created_count': int(job.get('created_count') or 0),
        'elapsed_seconds': _elapsed_seconds(job),
        'stages': _stages_for(job),
    }


def _job_sort_key(job):
    return (job.get('updated') or job.get('created') or '', job.get('created') or '')


def find_generation_job(job_id):
    user = current_user()
    uid = user['id'] if user else 0
    with GENERATION_JOBS_LOCK:
        job = GENERATION_JOBS.get(job_id)
        if job and job.get('user_id') == uid:
            return _job_view(job)
    job = _fetch_job(job_id, uid)
    if not job:
        return None
    with GENERATION_JOBS_LOCK:
        GENERATION_JOBS[job['id']] = job
    return _job_view(job)


def find_active_generation_job():
    user = current_user()
    uid = user['id'] if user else 0
    with GENERATION_JOBS_LOCK:
        active = [
            job for job in GENERATION_JOBS.values()
            if job.get('user_id') == uid and job.get('status') in ('queued', 'running')
        ]
    if active:
        return _job_view(max(active, key=_job_sort_key))
    job = _fetch_active_or_latest(uid)
    if job:
        with GENERATION_JOBS_LOCK:
            GENERATION_JOBS[job['id']] = job
        return _job_view(job)
    with GENERATION_JOBS_LOCK:
        cached = [job for job in GENERATION_JOBS.values() if job.get('user_id') == uid]
    return _job_view(max(cached, key=_job_sort_key)) if cached else None


def start_generation_job(cfg, replace=False):
    user = current_user()
    uid = user['id'] if user else 0
    with GENERATION_JOBS_LOCK:
        for job in GENERATION_JOBS.values():
            if job.get('user_id') == uid and job.get('status') in ('queued', 'running'):
                return _job_view(job)
        existing = _fetch_active_job(uid)
        if existing:
            GENERATION_JOBS[existing['id']] = existing
            return _job_view(existing)
        stamp = now()
        job_id = secrets.token_hex(8)
        job = {
            'id': job_id, 'user_id': uid, 'status': 'queued', 'stage': 'queued', 'progress': 0,
            'message': '排队中', 'error': None, 'created': stamp, 'updated': stamp,
            'finished': None, 'created_count': 0, 'replace': bool(replace), 'result': None,
        }
        GENERATION_JOBS[job_id] = job
        _insert_job(job)
    thread = threading.Thread(
        target=_run_generation_job, args=(job_id, cfg, user, bool(replace)), daemon=True
    )
    thread.start()
    return _job_view(job)


def _run_generation_job(job_id, cfg, user, replace):
    try:
        set_user(user)
        _patch_job(
            job_id, status='running', stage='profile', progress=5,
            message='正在准备生成场景',
        )

        def progress(pct, message):
            pct = max(0, min(100, int(pct)))
            _patch_job(job_id, progress=pct, message=message, stage=_stage_key_for_progress(pct))

        with llm.capture_usage(lambda event: record_usage(event, None, job_id)):
            ids = generate_scenarios(cfg, replace=replace, progress=progress)
        stamp = now()
        _patch_job(
            job_id, status='done', stage='done', progress=100,
            message='今天的场景准备好了', finished=stamp,
            created_count=len(ids), result=json.dumps(ids),
        )
    except Exception as err:
        _patch_job(
            job_id, status='error', stage='error', message='生成失败',
            error=str(err), finished=now(),
        )
    finally:
        set_user(None)
        cutoff = time.time() - 3600
        with GENERATION_JOBS_LOCK:
            for key, job in list(GENERATION_JOBS.items()):
                if job.get('status') in ('done', 'error') and job.get('finished'):
                    try:
                        if datetime.fromisoformat(job['finished']).timestamp() < cutoff:
                            GENERATION_JOBS.pop(key, None)
                    except (TypeError, ValueError):
                        pass


def _job_db_paths():
    paths = []
    try:
        if core_config.DB.exists():
            paths.append(core_config.DB)
    except OSError:
        pass
    try:
        if core_config.USERS.exists():
            for child in core_config.USERS.iterdir():
                if child.is_dir():
                    path = child / 'parley.sqlite3'
                    if path.exists():
                        paths.append(path)
    except OSError:
        pass
    seen, out = set(), []
    for path in paths:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def recover_generation_jobs():
    """Mark jobs left queued/running by a previous process as interrupted."""
    stamp = now()
    changed = 0
    for path in _job_db_paths():
        db = None
        try:
            db = sqlite3.connect(path, timeout=10)
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if 'generation_jobs' not in tables:
                continue
            cur = db.execute(
                '''UPDATE generation_jobs SET status='error', stage='error',
                   message=?, error=?, updated_at=?, finished_at=?
                   WHERE status IN ('queued','running')''',
                (RECOVERY_MESSAGE, RECOVERY_ERROR, stamp, stamp),
            )
            db.commit()
            changed += max(0, cur.rowcount or 0)
        except sqlite3.Error:
            pass
        finally:
            if db is not None:
                db.close()
    with GENERATION_JOBS_LOCK:
        GENERATION_JOBS.clear()
    return changed
