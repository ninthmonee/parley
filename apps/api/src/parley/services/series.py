"""Serialized story series, episode continuation and challenges."""
import json

from parley.content import prompts, story
from parley.core.errors import ApiError
from parley.db.connection import now, today
from parley.providers import llm
from parley.services.catalog import scenario_row, weak_types


def series_row(db, sid):
    row = db.execute('SELECT * FROM series WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('连续剧不存在', 404)
    data = json.loads(row['data'])
    data.update(id=row['id'], status=row['status'], created_at=row['created_at'])
    eps = {}
    for r in db.execute('SELECT * FROM scenarios WHERE series_id=? ORDER BY episode_no, id', (sid,)):
        eps[r['episode_no']] = scenario_row(r)
    recaps = []
    for ep in data['episodes']:
        sc = eps.get(ep['no'])
        ep['scenario_id'] = sc['id'] if sc else None
        ep['conversation'] = None
        if sc:
            conv = db.execute(
                '''SELECT c.id, c.status, d.data FROM conversations c
                   LEFT JOIN debriefs d ON d.conversation_id=c.id
                   WHERE c.scenario_id=? ORDER BY (c.status='done') DESC, c.id DESC LIMIT 1''',
                (sc['id'],),
            ).fetchone()
            if conv:
                deb = json.loads(conv['data']) if conv['data'] else None
                ep['conversation'] = {
                    'id': conv['id'], 'status': conv['status'],
                    'scores': deb['scores'] if deb else None,
                }
                if deb and deb.get('recap_en'):
                    recaps.append((ep['no'], deb['recap_en']))
        ep['state'] = (
            'done' if ep['conversation'] and ep['conversation']['status'] == 'done'
            else ('current' if sc else 'locked')
        )
    done = sum(1 for e in data['episodes'] if e['state'] == 'done')
    nxt = next((e for e in data['episodes'] if e['state'] != 'done'), None)
    if nxt and nxt['state'] == 'locked':
        nxt['state'] = 'next'
    data.update(done=done, next=nxt['no'] if nxt else None, recaps=recaps)
    return data


def active_series(db):
    row = db.execute(
        "SELECT id FROM series WHERE status='active' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return series_row(db, row['id']) if row else None


UNLOCK_MIN_DIFFICULTY = 2  # standard difficulty or harder
UNLOCK_MIN_TASK = 70


def good_conversations(db):
    """How many *different* everyday scenarios were passed at standard difficulty.

    Challenges unlock on this count. Retrying one scenario, practising on the
    easy setting or replaying challenges no longer adds to it, so a challenge
    cannot be unlocked by repeating something easy.
    """
    passed = set()
    for r in db.execute(
        '''SELECT c.scenario_id, d.data FROM debriefs d
           JOIN conversations c ON c.id=d.conversation_id
           JOIN scenarios s ON s.id=c.scenario_id
           WHERE s.challenge IS NULL AND COALESCE(c.difficulty, 2)>=?''', (UNLOCK_MIN_DIFFICULTY,)
    ):
        if json.loads(r['data'])['scores']['task'] >= UNLOCK_MIN_TASK:
            passed.add(r['scenario_id'])
    return len(passed)


def challenges(db):
    good = good_conversations(db)
    out = []
    for key, title, desc, need in story.CHALLENGES:
        best = None
        for r in db.execute(
            '''SELECT d.data FROM scenarios s JOIN conversations c ON c.scenario_id=s.id
               JOIN debriefs d ON d.conversation_id=c.id WHERE s.challenge=?''', (key,)
        ):
            score = json.loads(r['data'])['scores']['task']
            best = score if best is None else max(best, score)
        out.append({
            'key': key, 'title_zh': title, 'need': need, 'unlocked': good >= need,
            'remaining': max(0, need - good), 'best': best,
            'cleared': best is not None and best >= 70,
        })
    return out


def _required_text(value, name, limit):
    if not isinstance(value, str):
        raise ApiError(f'{name} 必须是文本')
    value = value.strip()
    if not value:
        raise ApiError(f'{name} 不能为空')
    return value[:limit]


def create(cfg, premise_key=None, premise=None):
    found = next((p for k, _, p in story.PREMISES if k == premise_key), None)
    premise = found or _required_text(premise, 'premise', 600)
    raw = llm.complete_json(
        cfg, story.series_messages(cfg['profile'], cfg['level'], premise), temperature=0.9,
        task='series', model=cfg.get('analysis_model') or None, timeout=240,
    )
    try:
        bible = story.clean_series(raw)
    except ValueError:
        raise ApiError('模型没有返回完整的剧集设定，请重试。', 502)
    from parley.db.connection import connect
    with connect() as db:
        db.execute("UPDATE series SET status='archived' WHERE status='active'")
        cur = db.execute(
            'INSERT INTO series(data, created_at) VALUES (?,?)',
            (json.dumps(bible, ensure_ascii=False), now()),
        )
        return series_row(db, cur.lastrowid)


def next_episode(cfg, sid):
    from parley.db.connection import connect
    from parley.services.scenarios import generate_scenarios

    with connect() as db:
        ser = series_row(db, sid)
        if not ser['next']:
            raise ApiError('这一季已经全部完成。')
        ep = next(e for e in ser['episodes'] if e['no'] == ser['next'])
        if ep['scenario_id']:
            return {'scenario_id': ep['scenario_id']}
        weak = weak_types(db)
    raw = llm.complete_json(
        cfg, story.episode_messages(ser, ep, ser['recaps'], cfg['level'], weak),
        temperature=0.8, task='episode',
    )
    sc = next((x for x in (prompts.clean_scenario(r) for r in raw.get('scenarios') or []) if x), None)
    if not sc:
        raise ApiError('这一集没有生成出来，请重试。', 502)
    member = story.cast_member(ser, ep['partner'])
    sc['partner'].update({
        k: member[k] for k in ('name', 'gender', 'role', 'persona_zh', 'voice') if member.get(k)
    })
    sc['category'] = ep['category']
    sc['memory'] = [r for _, r in ser['recaps']]
    sc['episode'] = {'no': ep['no'], 'title_zh': ep['title_zh'], 'series_title_zh': ser['title_zh']}
    with connect() as db:
        cur = db.execute(
            '''INSERT INTO scenarios(day, category, data, custom, created_at, series_id, episode_no)
               VALUES (?,?,?,0,?,?,?)''',
            (today().isoformat(), sc['category'], json.dumps(sc, ensure_ascii=False),
             now(), sid, ep['no']),
        )
        return {'scenario_id': cur.lastrowid}


def start_challenge(cfg, key):
    from parley.db.connection import connect
    from parley.services.catalog import get_scenario, new_conversation
    from parley.services.scenarios import generate_scenarios

    challenge = next((c for c in story.CHALLENGES if c[0] == key), None)
    if not challenge:
        raise ApiError('挑战不存在', 404)
    with connect() as db:
        if good_conversations(db) < challenge[3]:
            raise ApiError(f'还没解锁：需要完成 {challenge[3]} 场任务分 70 以上的对话。')
    sid = generate_scenarios(cfg, custom=story.challenge_request(challenge[2]), challenge=challenge[0])[0]
    with connect() as db:
        return {'id': new_conversation(db, get_scenario(db, sid), 3)}
