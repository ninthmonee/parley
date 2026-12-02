"""Weekly report and trends: errors, mastery, review retention and speaking."""

import json
from datetime import date, timedelta

from parley.db.connection import today

from .transfer import _expression_text, _matchable_phrase, _normalized_phrase, _phrase_in


def _empty_speech():
    return {'samples': 0, 'avg_wpm': 0, 'avg_pauses': 0, 'avg_fillers': 0}


def _speech_summary_row(row):
    if not row:
        return _empty_speech()
    return {
        'samples': int(row['samples'] or 0),
        'avg_wpm': round(float(row['avg_wpm'] or 0), 1),
        'avg_pauses': round(float(row['avg_pauses'] or 0), 1),
        'avg_fillers': round(float(row['avg_fillers'] or 0), 1),
    }


def _speech_between(db, start, end):
    """Speech aggregates for the half-open range [start, end)."""
    row = db.execute(
        '''SELECT COUNT(*) samples, AVG(wpm) avg_wpm, AVG(pauses) avg_pauses,
                  AVG(fillers) avg_fillers
           FROM speech_attempts WHERE created_at>=? AND created_at<?''',
        (start.isoformat(), end.isoformat()),
    ).fetchone()
    return _speech_summary_row(row)


def _review_between(db, start, end):
    row = db.execute(
        '''SELECT COUNT(*) reviewed,
                  COALESCE(SUM(CASE WHEN result IN ('good','easy') THEN 1 ELSE 0 END), 0) retained
           FROM reviews WHERE reviewed_at>=? AND reviewed_at<?''',
        (start.isoformat(), end.isoformat()),
    ).fetchone()
    reviewed = int(row['reviewed'] or 0)
    retained = int(row['retained'] or 0)
    return {
        'reviewed': reviewed,
        'retained': retained,
        'rate': round(retained / reviewed, 3) if reviewed else 0,
    }


def _mistakes_between(db, start, end):
    start_value, end_value = start.isoformat(), end.isoformat()
    total = db.execute(
        '''SELECT COUNT(*) FROM items
           WHERE kind='mistake' AND deleted=0 AND created_at>=? AND created_at<?''',
        (start_value, end_value),
    ).fetchone()[0]
    recurring = db.execute(
        '''SELECT COUNT(*) FROM items i
           WHERE i.kind='mistake' AND i.deleted=0
             AND i.created_at>=? AND i.created_at<?
             AND i.error_type IS NOT NULL AND i.error_type<>''
             AND EXISTS (
               SELECT 1 FROM items p
               WHERE p.kind='mistake' AND p.deleted=0
                 AND p.error_type=i.error_type
                 AND p.created_at<i.created_at
                 AND p.conversation_id<>i.conversation_id
             )''',
        (start_value, end_value),
    ).fetchone()[0]
    return {'mistakes': int(total or 0), 'recurring': int(recurring or 0)}


def _expression_reuse_between(db, start, end):
    """How many saved expressions were actively reused inside one date range."""
    phrases = []
    for row in db.execute(
        '''SELECT id, conversation_id, data, created_at FROM items
           WHERE kind='expression' AND saved=1 AND deleted=0 AND created_at<?
           ORDER BY created_at, id''', (end.isoformat(),)
    ):
        try:
            data = json.loads(row['data'])
        except (TypeError, ValueError):
            continue
        phrase = _matchable_phrase(_expression_text(data))
        if phrase:
            phrases.append({'created_at': row['created_at'] or '', 'phrase': phrase})
    messages = []
    for row in db.execute(
        '''SELECT content, created_at FROM messages
           WHERE role='user' AND created_at>=? AND created_at<?
           ORDER BY created_at, id''', (start.isoformat(), end.isoformat())
    ):
        text = _normalized_phrase(row['content'])
        if text:
            messages.append({'text': text, 'created_at': row['created_at'] or ''})
    reused = sum(
        1 for item in phrases
        if any(
            message['created_at'] > item['created_at'] and _phrase_in(item['phrase'], message['text'])
            for message in messages
        )
    )
    total = len(phrases)
    return {'total': total, 'reused': reused, 'rate': round(reused / total, 3) if total else 0}


def _period_metrics(db, start, end):
    """Aggregate the outcome metrics used by the weekly report."""
    end_exclusive = end + timedelta(days=1)
    sessions = db.execute(
        '''SELECT COUNT(*) FROM conversations c
           LEFT JOIN debriefs d ON d.conversation_id=c.id
           WHERE c.status='done'
             AND COALESCE(c.finished_at, d.created_at)>=?
             AND COALESCE(c.finished_at, d.created_at)<?''',
        (start.isoformat(), end_exclusive.isoformat()),
    ).fetchone()[0]
    active_days = db.execute(
        '''SELECT COUNT(DISTINCT substr(created_at,1,10)) FROM messages
           WHERE role='user' AND created_at>=? AND created_at<?''',
        (start.isoformat(), end_exclusive.isoformat()),
    ).fetchone()[0]
    review = _review_between(db, start, end_exclusive)
    mistakes = _mistakes_between(db, start, end_exclusive)
    reuse = _expression_reuse_between(db, start, end_exclusive)
    speech = _speech_between(db, start, end_exclusive)
    return {
        'start': start.isoformat(), 'end': end.isoformat(),
        'sessions': int(sessions or 0), 'active_days': int(active_days or 0),
        'reviewed': review['reviewed'], 'retained': review['retained'],
        'review_retention_rate': review['rate'],
        'mistakes': mistakes['mistakes'], 'recurring': mistakes['recurring'],
        'expression_reuse_rate': reuse['rate'],
        'expression_reuse_total': reuse['total'], 'expression_reuse_count': reuse['reused'],
        'speech': speech,
    }


def weekly_report(db):
    """This week versus the previous seven days, with deterministic deltas."""
    end = today()
    start = end - timedelta(days=6)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=6)
    current = _period_metrics(db, start, end)
    previous = _period_metrics(db, previous_start, previous_end)
    delta = {
        key: round(float(current.get(key) or 0) - float(previous.get(key) or 0), 3)
        for key in (
            'sessions', 'reviewed', 'review_retention_rate', 'mistakes',
            'recurring', 'expression_reuse_rate',
        )
    }
    for key in ('avg_wpm', 'avg_pauses', 'avg_fillers'):
        delta[key] = round(
            float(current['speech'].get(key) or 0) - float(previous['speech'].get(key) or 0), 1
        )
    retention = round(float(current['review_retention_rate'] or 0) * 100)
    summary = (
        f"本周完成 {current['sessions']} 场对话，复习 {current['reviewed']} 次"
        f"（保留率 {retention}%），记录 {current['mistakes']} 处错误。"
    )
    if previous['reviewed']:
        summary += f"上周复习 {previous['reviewed']} 次，保留率 {round(float(previous['review_retention_rate'] or 0) * 100)}%。"
    return {
        'current': current, 'previous': previous, 'delta': delta, 'summary_zh': summary,
    }


def error_type_trend(db, weeks=8):
    """Weekly mistake counts for the last N calendar weeks."""
    end = today()
    current_start = end - timedelta(days=end.weekday())
    first_start = current_start - timedelta(days=7 * (weeks - 1))
    buckets = {
        (first_start + timedelta(days=7 * index)).isoformat(): {}
        for index in range(weeks)
    }
    for row in db.execute(
        '''SELECT substr(created_at,1,10) day, error_type, COUNT(*) n
           FROM items
           WHERE kind='mistake' AND deleted=0
             AND error_type IS NOT NULL AND error_type<>''
             AND created_at>=?
           GROUP BY day, error_type''', (first_start.isoformat(),)
    ):
        try:
            day = date.fromisoformat(row['day'])
        except (TypeError, ValueError):
            continue
        week_start = (day - timedelta(days=day.weekday())).isoformat()
        if week_start in buckets:
            buckets[week_start][row['error_type']] = buckets[week_start].get(row['error_type'], 0) + int(row['n'] or 0)
    out = []
    for week_start in sorted(buckets):
        start = date.fromisoformat(week_start)
        types = buckets[week_start]
        out.append({
            'week_start': week_start,
            'week_end': (start + timedelta(days=6)).isoformat(),
            'total': sum(types.values()),
            'types': types,
        })
    return out


def mastery_stats(db, fixed_after_days=30):
    """Observed time between the first and last appearance of each error type."""
    items = []
    for row in db.execute(
        '''SELECT error_type, MIN(created_at) first_at, MAX(created_at) last_at,
                  COUNT(DISTINCT conversation_id) appearances
           FROM items
           WHERE kind='mistake' AND deleted=0
             AND error_type IS NOT NULL AND error_type<>''
           GROUP BY error_type'''
    ):
        first_day = (row['first_at'] or '')[:10]
        last_day = (row['last_at'] or '')[:10]
        try:
            days = max(0, (date.fromisoformat(last_day) - date.fromisoformat(first_day)).days)
        except (TypeError, ValueError):
            days = 0
        fixed = bool(last_day) and last_day < (today() - timedelta(days=fixed_after_days)).isoformat()
        items.append({
            'type': row['error_type'],
            'first_at': first_day, 'last_at': last_day,
            'days': days, 'appearances': int(row['appearances'] or 0),
            'fixed': fixed,
            'status': 'fixed' if fixed else ('recurring' if int(row['appearances'] or 0) >= 2 else 'observing'),
        })
    fixed_items = [item for item in items if item['fixed']]
    items.sort(key=lambda item: (-item['days'], item['type']))
    average = (
        round(sum(item['days'] for item in fixed_items) / len(fixed_items), 1)
        if fixed_items else 0
    )
    return {
        'avg_mastery_days': average,
        'mastered_types': len(fixed_items),
        'observed_types': len(items),
        'items': items[:12],
    }


def review_retention(db, weeks=8):
    """Overall and weekly retention from the review ledger."""
    cutoff = today() - timedelta(days=89)
    rows = list(db.execute(
        '''SELECT reviewed_at, result FROM reviews
           WHERE reviewed_at>=? ORDER BY reviewed_at''', (cutoff.isoformat(),)
    ))
    reviewed = len(rows)
    retained = sum(1 for row in rows if row['result'] in ('good', 'easy'))
    current_start = today() - timedelta(days=today().weekday())
    buckets = {
        (current_start - timedelta(days=7 * index)).isoformat(): {'reviewed': 0, 'retained': 0}
        for index in range(weeks - 1, -1, -1)
    }
    for row in rows:
        try:
            day = date.fromisoformat((row['reviewed_at'] or '')[:10])
        except (TypeError, ValueError):
            continue
        week_start = (day - timedelta(days=day.weekday())).isoformat()
        if week_start in buckets:
            buckets[week_start]['reviewed'] += 1
            if row['result'] in ('good', 'easy'):
                buckets[week_start]['retained'] += 1
    weekly = []
    for week_start in sorted(buckets):
        item = buckets[week_start]
        weekly.append({
            'week_start': week_start,
            'reviewed': item['reviewed'],
            'retained': item['retained'],
            'rate': round(item['retained'] / item['reviewed'], 3) if item['reviewed'] else 0,
        })
    return {
        'reviewed': reviewed,
        'retained': retained,
        'rate': round(retained / reviewed, 3) if reviewed else 0,
        'weeks': weekly,
    }


def speech_stats(db, weeks=8):
    """Overall speech summary plus weekly samples for the progress page."""
    current_start = today() - timedelta(days=today().weekday())
    first_start = current_start - timedelta(days=7 * (weeks - 1))
    rows = list(db.execute(
        '''SELECT substr(created_at,1,10) day, wpm, pauses, fillers
           FROM speech_attempts WHERE created_at>=? ORDER BY created_at''',
        (first_start.isoformat(),),
    ))
    buckets = {
        (first_start + timedelta(days=7 * index)).isoformat(): []
        for index in range(weeks)
    }
    for row in rows:
        try:
            day = date.fromisoformat(row['day'])
        except (TypeError, ValueError):
            continue
        week_start = (day - timedelta(days=day.weekday())).isoformat()
        buckets.setdefault(week_start, []).append(row)
    weekly = []
    for week_start in sorted(buckets):
        samples = buckets[week_start]
        weekly.append({
            'week_start': week_start,
            'samples': len(samples),
            **_avg_speech(samples),
        })
    return {
        **_avg_speech(rows),
        'weekly': weekly,
    }


def _avg_speech(rows):
    samples = len(rows)
    if not samples:
        return _empty_speech()
    return {
        'samples': samples,
        'avg_wpm': round(sum(float(row['wpm'] or 0) for row in rows) / samples, 1),
        'avg_pauses': round(sum(float(row['pauses'] or 0) for row in rows) / samples, 1),
        'avg_fillers': round(sum(float(row['fillers'] or 0) for row in rows) / samples, 1),
    }


def _conversation_speech(db, cid):
    row = db.execute(
        '''SELECT COUNT(*) samples, AVG(wpm) avg_wpm, AVG(pauses) avg_pauses,
                  AVG(fillers) avg_fillers
           FROM speech_attempts WHERE conversation_id=?''', (cid,)
    ).fetchone()
    return _speech_summary_row(row)


def conversation_speech(db, cid):
    """This conversation's speech metrics, plus the previous attempt at the same scene."""
    current = _conversation_speech(db, cid)
    scenario = db.execute(
        'SELECT scenario_id FROM conversations WHERE id=?', (cid,)
    ).fetchone()
    previous = _empty_speech()
    previous_id = None
    if scenario:
        row = db.execute(
            '''SELECT c.id FROM conversations c
               JOIN speech_attempts s ON s.conversation_id=c.id
               WHERE c.scenario_id=? AND c.id<?
               GROUP BY c.id ORDER BY c.id DESC LIMIT 1''',
            (scenario['scenario_id'], cid),
        ).fetchone()
        if row:
            previous_id = row['id']
            previous = _conversation_speech(db, previous_id)
    delta = {}
    for key in ('avg_wpm', 'avg_pauses', 'avg_fillers'):
        delta[key] = (
            round(float(current[key]) - float(previous[key]), 1)
            if current['samples'] and previous['samples'] else None
        )
    return {
        'current': current,
        'previous': previous,
        'previous_conversation_id': previous_id,
        'delta': delta,
    }
