"""Grammar topic scores, lessons, drills and answer checking."""
import json
from datetime import timedelta

from parley.content import grammar as grammar_content
from parley.core.errors import ApiError
from parley.db.connection import connect, now, today
from parley.providers import llm


def topic_scores(db):
    """Per topic: attempts, best and last score from finished grammar sessions."""
    out = {}
    for r in db.execute('SELECT * FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id'):
        items, results = json.loads(r['items']), json.loads(r['results'])
        per = {}
        for i, it in enumerate(items):
            res = results.get(str(i))
            if not res:
                continue
            got = {'correct': 1, 'close': 0.5}.get(res['verdict'], 0)
            a = per.setdefault(it['topic'], [0, 0])
            a[0] += got
            a[1] += 1
        for key, (got, total) in per.items():
            pct = round(got / total * 100)
            t = out.setdefault(key, {'attempts': 0, 'best': 0, 'last': 0, 'last_at': ''})
            t['attempts'] += 1
            t['last'] = pct
            t['last_at'] = r['finished_at'][:10]
            if total >= 3:
                t['best'] = max(t['best'], pct)
    return out


def studying_topics(db):
    scores = topic_scores(db)
    since = (today() - timedelta(days=14)).isoformat()
    return [
        k for k, v in sorted(scores.items(), key=lambda kv: kv[1]['last_at'], reverse=True)
        if v['last_at'] >= since and v['best'] < 80
    ]


def recommended_topics(db, limit=3):
    since = (today() - timedelta(days=30)).isoformat()
    counts = {
        r['error_type']: r['n'] for r in db.execute(
            '''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0
               AND created_at>=? GROUP BY error_type''', (since,)
        )
    }
    scores = topic_scores(db)
    ranked = []
    for key, t in grammar_content.TOPIC.items():
        n = sum(counts.get(e, 0) for e in t['error_types'] if e != 'other')
        if n and scores.get(key, {}).get('best', 0) < 80:
            ranked.append((n, key))
    return [k for _, k in sorted(ranked, reverse=True)[:limit]]


def topic_status(score):
    if not score:
        return 'new'
    return 'mastered' if score['best'] >= 80 else 'learning'


def grammar_session(db, sid):
    row = db.execute('SELECT * FROM grammar_sessions WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('练习不存在', 404)
    out = dict(row)
    out['items'] = json.loads(row['items'])
    out['results'] = json.loads(row['results'])
    out['story'] = json.loads(row['story']) if row['story'] else None
    out['topics'] = sorted({i['topic'] for i in out['items']})
    out['title_zh'] = (
        grammar_content.TOPIC[row['topic']]['title_zh']
        if row['topic'] in grammar_content.TOPIC else '混合练习'
    )
    return out


def lesson(cfg, key, regenerate=False):
    if key not in grammar_content.TOPIC:
        raise ApiError('Not found', 404)
    with connect() as db:
        row = db.execute('SELECT data FROM grammar_lessons WHERE topic=?', (key,)).fetchone()
    if row and not regenerate:
        return json.loads(row['data'])
    raw = llm.complete_json(
        cfg,
        grammar_content.lesson_messages(grammar_content.TOPIC[key], cfg['profile'], cfg['level']),
        temperature=0.5, task='grammar_lesson', model=cfg.get('analysis_model') or None,
    )
    try:
        cleaned = grammar_content.clean_lesson(raw)
    except ValueError:
        raise ApiError('模型没有返回可用的讲解，请重试。', 502)
    with connect() as db:
        db.execute(
            'INSERT OR REPLACE INTO grammar_lessons(topic, data, created_at) VALUES (?,?,?)',
            (key, json.dumps(cleaned, ensure_ascii=False), now()),
        )
    return cleaned


def drill(cfg, topic):
    with connect() as db:
        if topic == 'mix':
            keys = studying_topics(db) + recommended_topics(db)
            keys = list(dict.fromkeys(keys))[:4] or ['articles', 'present_perfect', 'modals_polite']
        elif topic in grammar_content.TOPIC:
            keys = [topic]
        else:
            raise ApiError('未知的语法专题')
        recent = []
        for r in db.execute('SELECT items FROM grammar_sessions ORDER BY id DESC LIMIT 6'):
            recent += [i['prompt'] for i in json.loads(r['items'])]
    topics = [grammar_content.TOPIC[k] for k in keys]
    raw = llm.complete_json(
        cfg,
        grammar_content.exercise_messages(topics, cfg['profile'], cfg['level'], recent),
        temperature=0.8, task='grammar_drill',
    )
    try:
        items = grammar_content.clean_items(raw, keys)
    except ValueError:
        raise ApiError('模型没有返回可用的题目，请重试。', 502)
    with connect() as db:
        cur = db.execute(
            '''INSERT INTO grammar_sessions(topic, items, created_at, story)
               VALUES (?,?,?,?)''',
            (topic, json.dumps(items, ensure_ascii=False), now(),
             json.dumps(grammar_content.clean_story(raw), ensure_ascii=False)),
        )
        return grammar_session(db, cur.lastrowid)


def check(cfg, sid, index, answer='', skip=False):
    with connect() as db:
        sess = grammar_session(db, sid)
    try:
        idx = int(index)
        item = sess['items'][idx]
    except (TypeError, ValueError, IndexError):
        raise ApiError('题号不对')
    if skip:
        answer = ''
        result = {
            'verdict': 'wrong', 'feedback_zh': '', 'better': item['answers'][0], 'skipped': True,
        }
    else:
        if not isinstance(answer, str):
            raise ApiError('answer 必须是文本')
        answer = answer.strip()[:600]
        if not answer:
            raise ApiError('answer 不能为空')
        if grammar_content.quick_verdict(item, answer):
            result = {'verdict': 'correct', 'feedback_zh': '完全正确。', 'better': answer}
        else:
            raw = llm.complete_json(
                cfg, grammar_content.check_messages(item, answer),
                temperature=0.2, task='grammar_check', timeout=60,
            )
            result = {
                'verdict': raw.get('verdict') if raw.get('verdict') in ('correct', 'close', 'wrong') else 'close',
                'feedback_zh': str(raw.get('feedback_zh') or '')[:500],
                'better': str(raw.get('better') or item['answers'][0])[:500],
            }
    result['answer'] = answer
    with connect() as db:
        sess = grammar_session(db, sid)
        sess['results'][str(idx)] = result
        db.execute(
            'UPDATE grammar_sessions SET results=? WHERE id=?',
            (json.dumps(sess['results'], ensure_ascii=False), sid),
        )
        if result['verdict'] != 'correct':
            topic = grammar_content.TOPIC[item['topic']]
            prompt_zh = (
                item['prompt'] if item['type'] in ('translate', 'situation')
                else f"{item['instruction_zh']}：{item['prompt']}"
            )
            mistake = {
                'original': answer,
                'corrected': result['better'] or item['answers'][0],
                'skipped': bool(skip),
                'type': topic['error_types'][0],
                'explanation_zh': result['feedback_zh'] or item['explanation_zh'],
                'practice': {
                    'prompt_zh': prompt_zh,
                    'answer': item['answers'][0],
                    'answers': list(item['answers']),
                },
                'source': 'grammar', 'topic': item['topic'], 'turn': 0,
            }
            db.execute(
                '''INSERT INTO items(kind, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,?,1,?,?)''',
                (json.dumps(mistake, ensure_ascii=False), mistake['type'],
                 (today() + timedelta(days=1)).isoformat(), now()),
            )
    return result


def finish(sid):
    with connect() as db:
        sess = grammar_session(db, sid)
        got = sum({'correct': 1, 'close': 0.5}.get(r['verdict'], 0) for r in sess['results'].values())
        score = round(got / max(1, len(sess['items'])) * 100)
        db.execute(
            'UPDATE grammar_sessions SET score=?, finished_at=? WHERE id=?', (score, now(), sid)
        )
        return grammar_session(db, sid)
