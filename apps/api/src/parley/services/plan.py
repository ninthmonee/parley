"""A small, deterministic planner for the 10/20/30-minute daily session.

The plan is assembled from data that already exists for Today: due review
cards, today's scenarios, unfinished conversations and the recommended grammar
topic.  It never calls a model, so opening the plan is cheap and instant.
"""
from __future__ import annotations

from parley.content import grammar as grammar_content
from parley.core.errors import ApiError
from parley.db.connection import connect, now, today
from parley.services import grammar as grammar_service
from parley.services.catalog import scenario_row

PLAN_MINUTES = (10, 20, 30)


def _int(value, fallback=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _scenario_minutes(scenario):
    return max(4, min(12, _int(scenario.get('minutes'), 8)))


def _review_counts(db):
    row = db.execute(
        '''SELECT COUNT(*) AS total,
                  COALESCE(SUM(CASE WHEN reps=0 THEN 1 ELSE 0 END), 0) AS new_due
           FROM items
           WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?''',
        (now(),),
    ).fetchone()
    total = _int(row['total'] if row else 0)
    new_due = min(total, _int(row['new_due'] if row else 0))
    return total, new_due, max(0, total - new_due)


def _scenario_choices(db):
    day = today().isoformat()
    scenarios = [
        scenario_row(row) for row in db.execute(
            '''SELECT * FROM scenarios
               WHERE day=? AND series_id IS NULL AND challenge IS NULL
               ORDER BY custom, id''',
            (day,),
        )
    ]
    conversations = {
        row['scenario_id']: {'id': row['id'], 'status': row['status']}
        for row in db.execute(
            'SELECT id, scenario_id, status FROM conversations WHERE day=? ORDER BY id',
            (day,),
        )
    }
    for scenario in scenarios:
        scenario['conversation'] = conversations.get(scenario['id'])
    return scenarios


def _grammar_choice(db):
    studying = grammar_service.studying_topics(db)
    recommended = grammar_service.recommended_topics(db)
    keys = studying + [key for key in recommended if key not in studying]
    if not keys:
        return None
    key = keys[0]
    topic = grammar_content.TOPIC.get(key)
    if not topic:
        return None
    return {
        'key': key,
        'title_zh': topic.get('title_zh') or key,
        'title_en': topic.get('title_en') or '',
        'reason': 'studying' if key in studying else 'errors',
    }


def _pick_main(scenarios):
    if not scenarios:
        return None
    for scenario in scenarios:
        if (scenario.get('conversation') or {}).get('status') == 'active':
            return scenario
    for scenario in scenarios:
        if not scenario.get('conversation'):
            return scenario
    for scenario in scenarios:
        if (scenario.get('conversation') or {}).get('status') != 'done':
            return scenario
    return scenarios[0]


def _block(kind, minutes, title, detail, href, meta=None):
    return {
        'kind': kind,
        'minutes': int(minutes),
        'title': title,
        'detail': detail,
        'href': href,
        'meta': meta or {},
    }


def build_plan(minutes=20):
    """Return a budgeted plan for the signed-in user's current database."""
    minutes = _int(minutes, 20)
    if minutes not in PLAN_MINUTES:
        raise ApiError('minutes 必须是 10 / 20 / 30', 400)

    with connect() as db:
        review_due, new_due, review_only_due = _review_counts(db)
        scenarios = _scenario_choices(db)
        grammar_choice = _grammar_choice(db)

    main = _pick_main(scenarios)
    second = next(
        (item for item in scenarios
         if (not main or item['id'] != main['id'])
         and (item.get('conversation') or {}).get('status') != 'done'),
        None,
    ) or next((item for item in scenarios if not main or item['id'] != main['id']), None)
    remaining = minutes
    blocks = []

    # Opening: orient the learner around the main task instead of asking them
    # to choose between four different entry points.
    if remaining >= 4:
        href = f'#today/{main["id"]}' if main else '#today'
        detail = (
            f'今天的主场景是「{main.get("title_zh") or main.get("title")}」，'
            '先看一眼目标和完成标准。'
            if main else '先看一眼今天的任务，再决定从哪一块开始。'
        )
        blocks.append(_block(
            'warmup', 1, '开场：确认今天的目标', detail, href,
            {'scenario_id': main['id'] if main else None},
        ))
        remaining -= 1

    # Review goes first because the older a due card gets, the more expensive
    # it becomes to relearn.
    if review_due > 0 and remaining >= 5:
        base = {10: 3, 20: 5, 30: 7}[minutes]
        review_minutes = min(base, max(2, remaining - 4))
        review_minutes = min(review_minutes, review_due)
        if review_minutes >= 1:
            count = min(review_due, max(1, review_minutes * 2))
            new_count = min(new_due, count)
            review_count = max(0, count - new_count)
            meta = {
                'due': review_due,
                'new_due': new_due,
                'review_due': review_only_due,
                'count': count,
                'new_count': new_count,
                'review_count': review_count,
            }
            detail = (
                f'先做 {count} 张，其中新卡 {new_count} 张、到期复习 {review_count} 张。'
                if new_count else f'先做 {count} 张到期复习，把快忘掉的表达重新说一遍。'
            )
            blocks.append(_block(
                'review', review_minutes, f'复习 {count} 张卡', detail, '#review', meta,
            ))
            remaining -= review_minutes

    # Main scene.  Keep at least 4 minutes for it even when the review block
    # above had to be compressed.
    if main:
        main_minutes = min(_scenario_minutes(main), max(4, remaining))
        main_minutes = max(1, min(main_minutes, remaining))
        status = (main.get('conversation') or {}).get('status')
        if status == 'active':
            title = f'继续：{main.get("title_zh") or main.get("title")}'
            detail = '接着上次的对话说完，不需要重新开场。'
        elif status == 'done':
            title = f'再练一次：{main.get("title_zh") or main.get("title")}'
            detail = '已经复盘过，这次换一个更自然或更有说服力的说法。'
        else:
            title = f'主场景：{main.get("title_zh") or main.get("title")}'
            detail = main.get('goal_zh') or '完成这场对话的目标。'
        blocks.append(_block(
            'scene', main_minutes, title, detail, f'#today/{main["id"]}',
            {
                'scenario_id': main['id'],
                'status': status,
                'difficulty': main.get('difficulty'),
            },
        ))
        remaining -= main_minutes

    # Grammar is the optional stretch block.  10-minute sessions skip it when
    # review already used the budget.
    if grammar_choice and remaining >= 4:
        grammar_minutes = min(5 if minutes >= 20 else 4, remaining)
        detail = (
            '正在学的专题，再用一组短练习巩固一下。'
            if grammar_choice['reason'] == 'studying'
            else '最近对话里这类错误最多，练完马上用进主场景。'
        )
        blocks.append(_block(
            'grammar', grammar_minutes, f'语法：{grammar_choice["title_zh"]}',
            detail, f'#topic/{grammar_choice["key"]}', grammar_choice,
        ))
        remaining -= grammar_minutes

    # Use whatever is left instead of leaving a mysterious gap.  A second
    # scenario is the most valuable filler; otherwise rotate back to review or
    # a quiet look at today's history.
    if remaining >= 4:
        extra_minutes = min(remaining, 10)
        if second:
            blocks.append(_block(
                'extra', extra_minutes,
                f'加练：{second.get("title_zh") or second.get("title")}',
                '还有余力就换一个场景，把今天学到的表达再用一次。',
                f'#today/{second["id"]}',
                {'scenario_id': second['id'], 'difficulty': second.get('difficulty')},
            ))
        elif review_due > 0:
            blocks.append(_block(
                'extra', extra_minutes, '再复习一轮',
                '把今天已经复习过的卡再快速过一遍，重点看还不熟的。', '#review',
            ))
        elif grammar_choice:
            blocks.append(_block(
                'extra', extra_minutes, '语法加练',
                '用一组混合练习把今天的语法点再走一遍。', '#grammar/mix',
            ))
        else:
            blocks.append(_block(
                'extra', extra_minutes, '轻松回顾',
                '翻一翻最近的记录，挑一句想说得更好的话。', '#history',
            ))
        remaining -= extra_minutes

    total = sum(block['minutes'] for block in blocks)
    labels = {
        'warmup': '开场',
        'review': '复习',
        'scene': '主场景',
        'grammar': '语法',
        'extra': '加练',
    }
    outline = ' → '.join(f'{labels[b["kind"]]} {b["minutes"]} 分钟' for b in blocks)
    summary = f'{minutes} 分钟计划：{outline}。' if outline else f'{minutes} 分钟计划：先看一下今天的任务。'
    next_block = next(
        (block for block in blocks if block['kind'] in ('review', 'scene', 'grammar', 'extra')),
        blocks[0] if blocks else None,
    )
    return {
        'minutes': minutes,
        'total_minutes': total,
        'remaining_minutes': max(0, minutes - total),
        'summary_zh': summary,
        'blocks': blocks,
        'review_due': review_due,
        'new_due': new_due,
        'grammar': grammar_choice,
        'next': next_block,
    }
