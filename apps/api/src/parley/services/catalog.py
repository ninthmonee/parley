"""Scenario/conversation read models and high-level page payloads."""
import json
import random

from parley.content import grammar as grammar_content
from parley.content import prompts, story
from parley.core.errors import ApiError
from parley.core.settings import load_config
from parley.db.connection import connect, now, today
from parley.providers import tts
from parley.services import speech
from parley.services.usage import conversation_usage


def speaker_for(db, cid):
    row = db.execute('SELECT scenario_id FROM conversations WHERE id=?', (cid,)).fetchone()
    if not row:
        raise ApiError('对话不存在', 404)
    sc = get_scenario(db, row['scenario_id'])
    p = sc['partner']
    return {
        'kind': 'partner', 'name': p['name'], 'role': p.get('role', ''),
        'gender': p.get('gender') or tts.guess_gender(p['name']), 'voice': p.get('voice', ''),
    }


def scenario_row(row):
    data = json.loads(row['data'])
    data.update(id=row['id'], day=row['day'], custom=bool(row['custom']))
    keys = row.keys()
    data.update(
        series_id=row['series_id'] if 'series_id' in keys else None,
        episode_no=row['episode_no'] if 'episode_no' in keys else None,
        challenge=row['challenge'] if 'challenge' in keys else None,
    )
    return data


def new_conversation(db, sc, difficulty=None, listening=None):
    cfg = load_config()
    if difficulty not in (1, 2, 3):
        difficulty = sc.get('difficulty', 2)
    if listening is None:
        mode = cfg.get('listening_mode', 'sometimes')
        listening = mode == 'always' or (mode == 'sometimes' and random.random() < 0.3)
    cur = db.execute(
        'INSERT INTO conversations(scenario_id, day, started_at, difficulty, listening) VALUES (?,?,?,?,?)',
        (sc['id'], today().isoformat(), now(), difficulty, 1 if listening else 0),
    )
    db.execute(
        "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)",
        (cur.lastrowid, sc['opening_line'], now()),
    )
    return cur.lastrowid


def get_scenario(db, sid):
    row = db.execute('SELECT * FROM scenarios WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('场景不存在', 404)
    return scenario_row(row)


def history(db, cid):
    messages = [dict(r) for r in db.execute(
        '''SELECT id, role, content, feedback, translation, created_at FROM messages
           WHERE conversation_id=? ORDER BY id''', (cid,)
    )]
    recordings = {
        row['message_id']: speech.speech_view(row)
        for row in db.execute(
            'SELECT * FROM speech_attempts WHERE conversation_id=?', (cid,)
        )
    }
    for message in messages:
        message['speech'] = recordings.get(message['id'])
    return messages


def get_conversation(db, cid):
    row = db.execute('SELECT * FROM conversations WHERE id=?', (cid,)).fetchone()
    if not row:
        raise ApiError('对话不存在', 404)
    conv = dict(row)
    conv['scenario'] = get_scenario(db, row['scenario_id'])
    msgs = history(db, cid)
    for m in msgs:
        m['feedback'] = json.loads(m['feedback']) if m['feedback'] else None
        m['translation'] = json.loads(m['translation']) if m.get('translation') else None
    conv['messages'] = msgs
    d = db.execute('SELECT data FROM debriefs WHERE conversation_id=?', (cid,)).fetchone()
    conv['debrief'] = json.loads(d['data']) if d else None
    if conv['debrief']:
        conv['items'] = [item_row(r) for r in db.execute(
            'SELECT * FROM items WHERE conversation_id=? AND deleted=0 ORDER BY id', (cid,)
        )]
    conv['usage'] = conversation_usage(db, cid)
    return conv


def item_row(row):
    item = dict(row)
    raw_data = item.get('data')
    if isinstance(raw_data, dict):
        item['data'] = raw_data
    else:
        try:
            item['data'] = json.loads(raw_data or '{}')
        except (TypeError, ValueError):
            item['data'] = {}
    item['saved'] = bool(item.get('saved'))
    item['suspended'] = bool(item.get('suspended'))

    from parley.services import review

    item['entry_type'] = item.get('entry_type') or review.infer_entry_type(item['data'])
    item['stage'] = int(item.get('stage') or 0)
    item['stability'] = float(item.get('stability') or 0)
    item['difficulty'] = float(item.get('difficulty') or 5)
    item['reps'] = int(item.get('reps') or 0)
    item['lapses'] = int(item.get('lapses') or 0)
    item['fsrs_state'] = item.get('fsrs_state') or 'new'
    item['elapsed_days'] = int(item.get('elapsed_days') or 0)
    item['scheduled_days'] = int(item.get('scheduled_days') or 0)

    meta = review.review_meta(item)
    item['review'] = meta
    item['review_preview'] = {**meta, **meta['preview']}
    item['preview'] = meta['preview']
    item['fsrs'] = review.fsrs_info(item)
    item['fsrs']['preview'] = meta['preview']
    item['interval_days'] = item['fsrs']['interval_days']
    return item


def weak_types(db, days=21, limit=3):
    from datetime import timedelta

    since = (today() - timedelta(days=days)).isoformat()
    rows = db.execute(
        '''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0
           AND created_at >= ? GROUP BY error_type ORDER BY n DESC LIMIT ?''', (since, limit),
    )
    return [
        prompts.ERROR_TYPES.get(r['error_type'], r['error_type']) + f' ({r["error_type"]})'
        for r in rows
    ]


def start_conversation(db, scenario_id, difficulty=None):
    sc = get_scenario(db, scenario_id)
    existing = db.execute(
        "SELECT id FROM conversations WHERE scenario_id=? AND status='active' ORDER BY id DESC LIMIT 1",
        (scenario_id,),
    ).fetchone()
    if existing and sc.get('series_id'):
        return {'id': existing['id']}
    return {'id': new_conversation(db, sc, difficulty)}


def today_page(cfg):
    from parley.services import grammar as grammar_service
    from parley.services import learner, review, series, stats

    with connect() as db:
        day = today().isoformat()
        scs = [scenario_row(r) for r in db.execute(
            '''SELECT * FROM scenarios WHERE day=? AND series_id IS NULL AND challenge IS NULL
               ORDER BY custom, id''', (day,)
        )]
        conv = {r['scenario_id']: dict(r) for r in db.execute(
            'SELECT id, scenario_id, status FROM conversations WHERE day=? ORDER BY id', (day,)
        )}
        for s in scs:
            c = conv.get(s['id'])
            s['conversation'] = {'id': c['id'], 'status': c['status']} if c else None
        st = stats.stats(db)
        learner_profile = learner.build_profile(db, cfg)
        studying = grammar_service.studying_topics(db)
        pick = (studying + grammar_service.recommended_topics(db))[:1]
        grammar_pick = None
        if pick:
            grammar_pick = {
                **grammar_content.TOPIC[pick[0]],
                'reason': 'studying' if pick[0] in studying else 'errors',
            }
        ser = series.active_series(db)
        series_brief = None
        if ser:
            nxt = next((e for e in ser['episodes'] if e['no'] == ser['next']), None)
            series_brief = {
                'id': ser['id'], 'title_zh': ser['title_zh'], 'title': ser['title'],
                'done': ser['done'], 'total': len(ser['episodes']), 'next': nxt,
            }
        return {
            'date': day, 'scenarios': scs, 'due': len(review.due_items(db, 200)),
            'streak': st['streak'], 'grammar': grammar_pick, 'series': series_brief,
            'challenges': series.challenges(db), 'provider': cfg['provider'],
            'profile_set': any(cfg['profile'].values()), 'level': cfg['level'],
            'learner_profile': learner_profile,
        }


def series_index(db):
    from parley.services.series import series_row

    rows = db.execute('SELECT id FROM series ORDER BY id DESC').fetchall()
    return {
        'series': [series_row(db, r['id']) for r in rows],
        'premises': [{'key': k, 'title_zh': t} for k, t, _ in story.PREMISES],
    }


def challenges_page(db):
    from parley.services.series import challenges, good_conversations

    return {'challenges': challenges(db), 'good': good_conversations(db)}


def grammar_overview(db):
    from parley.services import grammar as grammar_service

    scores = grammar_service.topic_scores(db)
    lessons = {r['topic'] for r in db.execute('SELECT topic FROM grammar_lessons')}
    topics = []
    for k, t in grammar_content.TOPIC.items():
        score = scores.get(k)
        topics.append({
            **t, **scores.get(k, {'attempts': 0, 'best': 0, 'last': 0, 'last_at': ''}),
            'status': grammar_service.topic_status(score), 'lesson_ready': k in lessons,
        })
    recent = [grammar_service.grammar_session(db, r['id']) for r in db.execute(
        'SELECT id FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 8'
    )]
    return {
        'groups': grammar_content.GROUPS, 'topics': topics,
        'recommended': grammar_service.recommended_topics(db),
        'studying': grammar_service.studying_topics(db),
        'recent': [
            {k: r[k] for k in ('id', 'topic', 'title_zh', 'score', 'finished_at')}
            for r in recent
        ],
    }


def topic_detail(db, key):
    from parley.services import grammar as grammar_service

    if key not in grammar_content.TOPIC:
        raise ApiError('Not found', 404)
    row = db.execute('SELECT data FROM grammar_lessons WHERE topic=?', (key,)).fetchone()
    score = grammar_service.topic_scores(db).get(key)
    return {
        'topic': grammar_content.TOPIC[key],
        'lesson': json.loads(row['data']) if row else None,
        'score': score, 'status': grammar_service.topic_status(score),
        'ex_types': grammar_content.EX_TYPES,
    }


def history_page(db):
    out = []
    for r in db.execute(
        '''SELECT c.*, s.data sdata, d.data ddata,
           (SELECT COUNT(*) FROM messages WHERE conversation_id=c.id AND role='user') turns,
           (SELECT COALESCE(SUM(total_tokens), 0) FROM usage_events WHERE conversation_id=c.id) tokens,
           (SELECT COALESCE(SUM(chars), 0) FROM usage_events WHERE conversation_id=c.id) chars,
           (SELECT COALESCE(SUM(cost), 0) FROM usage_events WHERE conversation_id=c.id AND priced=1) cost,
           (SELECT COUNT(*) FROM usage_events WHERE conversation_id=c.id AND priced=0) unpriced
           FROM conversations c JOIN scenarios s ON s.id=c.scenario_id
           LEFT JOIN debriefs d ON d.conversation_id=c.id ORDER BY c.id DESC LIMIT 300'''
    ):
        sc = json.loads(r['sdata'])
        out.append({
            'id': r['id'], 'day': r['day'], 'status': r['status'], 'turns': r['turns'],
            'episode': sc.get('episode'), 'difficulty': r['difficulty'],
            'title': sc['title'], 'title_zh': sc['title_zh'], 'category': sc['category'],
            'partner': sc['partner'], 'scores': json.loads(r['ddata'])['scores'] if r['ddata'] else None,
            'tokens': r['tokens'], 'chars': r['chars'], 'cost': round(float(r['cost'] or 0), 6),
            'unpriced': r['unpriced'],
        })
    return {'conversations': out}


def review_page(db, entry_type='all', cfg=None):
    from parley.services.review import calibration, due_items, review_limits, target_retention

    if entry_type in (None, ''):
        entry_type = 'all'
    if entry_type not in ('word', 'sentence', 'all'):
        raise ApiError('type 必须是 word / sentence / all')
    now_value = now()
    counts = {}
    for key in ('word', 'sentence'):
        total = db.execute(
            "SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND entry_type=?",
            (key,),
        ).fetchone()[0]
        due = db.execute(
            '''SELECT COUNT(*) FROM items
               WHERE deleted=0 AND saved=1 AND suspended=0 AND entry_type=? AND due<=?''',
            (key, now_value),
        ).fetchone()[0]
        suspended = db.execute(
            "SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1 AND suspended=1 AND entry_type=?",
            (key,),
        ).fetchone()[0]
        counts[key] = {'due': due, 'total': total, 'suspended': suspended}
    selected = None if entry_type == 'all' else entry_type
    limits = review_limits(db, cfg)
    target = target_retention(cfg)
    items = due_items(
        db, 200, selected,
        new_limit=limits['new_remaining'],
        review_limit=limits['review_remaining'],
        target=target,
    )
    total = sum(counts[key]['due'] for key in ('word', 'sentence')) \
        if entry_type == 'all' else counts[entry_type]['due']
    return {
        'items': items,
        'total': total,
        'queue_total': len(items),
        'counts': counts,
        'limits': limits,
        'target_retention': target,
        'calibration': calibration(db, target),
    }


def _item_counts(db):
    filters = {
        'all': ('deleted=0', ()),
        'word': ("deleted=0 AND entry_type='word'", ()),
        'sentence': ("deleted=0 AND entry_type='sentence'", ()),
        # Notebook's 生句/表达 tabs are sentence-only; counting word mistakes
        # and word expressions here would make the badges disagree with lists.
        'mistake': ("deleted=0 AND entry_type='sentence' AND kind='mistake'", ()),
        'expression': ("deleted=0 AND entry_type='sentence' AND kind='expression'", ()),
    }
    return {
        key: db.execute(f'SELECT COUNT(*) FROM items WHERE {where}', params).fetchone()[0]
        for key, (where, params) in filters.items()
    }


def _escape_like(text):
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _search_clause(db, query):
    """WHERE fragment matching items whose text contains ``query`` (any case).

    Uses the ``items_fts`` trigram index (db.migrations v2), which only looks
    at the text values inside an item, not its JSON key names. Trigrams need
    three characters, so shorter queries (most two-character Chinese words)
    scan the same index text with LIKE. Without FTS5 the raw columns are
    scanned instead.
    """
    has_fts = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='items_fts'"
    ).fetchone()
    if has_fts and len(query) >= 3:
        phrase = '"' + query.replace('"', '""') + '"'
        return 'id IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)', [phrase]
    pattern = '%' + _escape_like(query.lower()) + '%'
    if has_fts:
        return "id IN (SELECT rowid FROM items_fts WHERE LOWER(body) LIKE ? ESCAPE '\\')", [pattern]
    return (
        "(LOWER(COALESCE(data, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(error_type, '')) LIKE ? ESCAPE '\\')",
        [pattern, pattern],
    )


def items_page(db, limit=50, offset=0, q='', kind='', entry_type=''):
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 50
    try:
        offset = int(offset)
    except (TypeError, ValueError):
        offset = 0
    limit = max(1, min(200, limit))
    offset = max(0, offset)

    where = ['deleted=0']
    params = []
    if kind:
        where.append('kind=?')
        params.append(kind)
    if entry_type:
        where.append('entry_type=?')
        params.append(entry_type)
    query = (q or '').strip()[:200]
    if query:
        clause, values = _search_clause(db, query)
        where.append(clause)
        params.extend(values)
    clause = ' AND '.join(where)
    total = db.execute(f'SELECT COUNT(*) FROM items WHERE {clause}', params).fetchone()[0]
    rows = db.execute(
        f'SELECT * FROM items WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?',
        [*params, limit, offset],
    )
    return {
        'items': [item_row(r) for r in rows],
        'total': total,
        'counts': _item_counts(db),
        'error_types': prompts.ERROR_TYPES,
    }


def stats_page(db):
    from parley.services.stats import stats

    return {**stats(db), 'error_types': prompts.ERROR_TYPES}


def calendar_page(db, month=None):
    from parley.services.stats import calendar_month

    return calendar_month(db, month)
