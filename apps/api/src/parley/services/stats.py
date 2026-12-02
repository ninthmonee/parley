"""Streaks, practice statistics and calendar months."""
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta

from parley.db.connection import today


def streak(days_set):
    d, n = today(), 0
    if d.isoformat() not in days_set:
        d -= timedelta(days=1)
    while d.isoformat() in days_set:
        n += 1
        d -= timedelta(days=1)
    return n


def stats(db):
    active = {
        r['d'] for r in db.execute(
            "SELECT DISTINCT substr(created_at,1,10) d FROM messages WHERE role='user'"
        )
    }
    rows = db.execute(
        '''SELECT d.data, d.created_at, c.id cid, s.data sdata FROM debriefs d
           JOIN conversations c ON c.id=d.conversation_id JOIN scenarios s ON s.id=c.scenario_id
           ORDER BY d.created_at'''
    ).fetchall()
    sessions = []
    for r in rows:
        dd = json.loads(r['data'])
        sessions.append({
            'conversation_id': r['cid'], 'date': r['created_at'][:10], 'scores': dd['scores'],
            'category': json.loads(r['sdata'])['category'], 'title': json.loads(r['sdata'])['title'],
        })
    since = (today() - timedelta(days=30)).isoformat()
    errors = {
        r['error_type']: r['n'] for r in db.execute(
            '''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0
               AND created_at>=? GROUP BY error_type ORDER BY n DESC''', (since,)
        )
    }
    words = sum(
        len(re.findall(r"[A-Za-z']+", r['content']))
        for r in db.execute("SELECT content FROM messages WHERE role='user'")
    )
    reviewed = db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]
    speech_by_conversation = {
        row['conversation_id']: _speech_summary_row(row)
        for row in db.execute(
            '''SELECT conversation_id, COUNT(*) samples, AVG(wpm) avg_wpm,
                      AVG(pauses) avg_pauses, AVG(fillers) avg_fillers
               FROM speech_attempts GROUP BY conversation_id'''
        )
    }
    for session in sessions:
        session['speech'] = speech_by_conversation.get(
            session['conversation_id'], _empty_speech()
        )
    return {
        'streak': streak(active), 'days': len(active), 'sessions': sessions, 'errors': errors,
        'words': words, 'reviewed': reviewed, 'transfer': transfer_stats(db),
        'speech_by_conversation': [
            {'conversation_id': cid, **summary}
            for cid, summary in speech_by_conversation.items()
        ],
        'weekly': weekly_report(db),
        'error_trend': error_type_trend(db),
        'mastery': mastery_stats(db),
        'review_retention': review_retention(db),
        'speech': speech_stats(db),
    }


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


def transfer_stats(db, window_days=30):
    """Track whether a corrected error type keeps coming back.

    Each conversation can contribute at most one event per error type.  The
    first conversation in which a type appears is the baseline; every later
    conversation with that type is a recurrence.  This is deliberately based
    on the same deterministic mistake records used by review, not on a second
    LLM judgement.
    """
    events = defaultdict(dict)
    for row in db.execute(
        '''SELECT error_type, conversation_id, MIN(created_at) first_at,
                  MAX(created_at) last_at, COUNT(*) n
           FROM items
           WHERE kind='mistake' AND deleted=0
             AND error_type IS NOT NULL AND error_type<>''
             AND conversation_id IS NOT NULL
           GROUP BY error_type, conversation_id
           ORDER BY first_at, conversation_id'''
    ):
        events[row['error_type']][row['conversation_id']] = {
            'first_at': row['first_at'] or '', 'last_at': row['last_at'] or '',
            'count': int(row['n'] or 0),
        }

    cutoff = (today() - timedelta(days=window_days)).isoformat()
    by_type = []
    total_appearances = 0
    total_recurred = 0
    fixed_types = []
    for error_type, conversations in events.items():
        ordered = sorted(
            conversations.items(),
            key=lambda item: (item[1]['first_at'], item[0]),
        )
        appearances = len(ordered)
        recurred = max(0, appearances - 1)
        first_at = ordered[0][1]['first_at'] if ordered else ''
        last_at = max((item[1]['last_at'] for item in ordered), default='')
        last_day = last_at[:10]
        days_since = _days_since(last_day)
        total_appearances += appearances
        total_recurred += recurred
        if last_day and last_day < cutoff:
            status = 'fixed'
        elif appearances >= 2:
            status = 'recurring'
        else:
            status = 'observing'
        recent = sorted({
            item[1]['last_at'][:10] for item in ordered if item[1]['last_at']
        })[-5:]
        entry = {
            'type': error_type,
            'appearances': appearances,
            'recurred': recurred,
            'rate': round(recurred / appearances, 3) if appearances else 0,
            'first_at': first_at[:10],
            'last_at': last_day,
            'days_since': days_since,
            'status': status,
            'recent': recent,
        }
        by_type.append(entry)
        if status == 'fixed':
            fixed_types.append({
                'type': error_type, 'last_at': last_day, 'appearances': appearances,
                'days_since': days_since, 'status': status,
            })

    by_type.sort(key=lambda item: (-item['appearances'], item['type']))
    fixed_types.sort(key=lambda item: item['last_at'], reverse=True)
    tracked = [item for item in by_type if item['appearances'] >= 2]
    return {
        'window_days': window_days,
        'total_mistakes': total_appearances,
        'repeated': total_recurred,
        'recurrence_rate': round(total_recurred / total_appearances, 3) if total_appearances else 0,
        'types_tracked': len(tracked),
        'types_fixed': len(fixed_types),
        'by_type': by_type[:8],
        'fixed_types': fixed_types[:5],
        'expression_reuse': expression_reuse(db),
        'review_recurrence': review_recurrence(db),
    }


def _days_since(day):
    if not day:
        return 0
    try:
        return max(0, (today() - date.fromisoformat(day[:10])).days)
    except ValueError:
        return 0


def _normalized_phrase(text):
    value = unicodedata.normalize('NFKC', str(text or '')).lower()
    value = value.replace('’', "'").replace('‘', "'")
    value = re.sub(r"[^0-9a-z\u4e00-\u9fff' ]+", ' ', value)
    return re.sub(r'\s+', ' ', value).strip()


def _expression_text(data):
    if not isinstance(data, dict):
        return ''
    for key in ('en', 'corrected', 'text', 'answer', 'term', 'word', 'headword'):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:300]
    practice = data.get('practice')
    if isinstance(practice, dict):
        for key in ('answer', 'corrected', 'en'):
            value = practice.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:300]
    return ''


def _matchable_phrase(text):
    phrase = _normalized_phrase(text)
    if len(phrase) < 6:
        return ''
    words = phrase.split()
    if len(words) == 1 and len(phrase) < 7:
        return ''
    return phrase


def _phrase_in(phrase, text):
    return bool(phrase) and f' {phrase} ' in f' {text} '


def expression_reuse(db):
    """Check saved expressions against later user messages, deterministically."""
    phrases = []
    for row in db.execute(
        '''SELECT id, conversation_id, data, created_at
           FROM items
           WHERE kind='expression' AND saved=1 AND deleted=0
           ORDER BY created_at, id'''
    ):
        try:
            data = json.loads(row['data'])
        except (TypeError, ValueError):
            continue
        text = _expression_text(data)
        phrase = _matchable_phrase(text)
        if not phrase:
            continue
        phrases.append({
            'id': row['id'], 'conversation_id': row['conversation_id'],
            'text': text, 'phrase': phrase, 'created_at': row['created_at'] or '',
        })

    if not phrases:
        return {'total': 0, 'reused': 0, 'rate': 0, 'items': []}

    earliest = min((item['created_at'] for item in phrases if item['created_at']), default='')
    messages = []
    if earliest:
        for row in db.execute(
            '''SELECT id, conversation_id, content, created_at
               FROM messages WHERE role='user' AND created_at>=?
               ORDER BY created_at, id''', (earliest,)
        ):
            normalized = _normalized_phrase(row['content'])
            if normalized:
                messages.append({
                    'conversation_id': row['conversation_id'],
                    'text': normalized, 'created_at': row['created_at'] or '',
                })

    items = []
    reused_total = 0
    for item in phrases:
        matches = [
            message for message in messages
            if message['created_at'] > item['created_at']
            and _phrase_in(item['phrase'], message['text'])
        ]
        reused = bool(matches)
        reused_total += 1 if reused else 0
        first_at = matches[0]['created_at'][:10] if matches else ''
        last_at = matches[-1]['created_at'][:10] if matches else ''
        items.append({
            'id': item['id'],
            'text': item['text'],
            'reused': reused,
            'count': len(matches),
            'first_at': first_at,
            'last_at': last_at,
            'conversation_id': item['conversation_id'],
        })

    items.sort(key=lambda item: (-int(item['reused']), -item['count'], item['id']))
    total = len(items)
    return {
        'total': total,
        'reused': reused_total,
        'rate': round(reused_total / total, 3) if total else 0,
        'items': items[:20],
    }


def review_recurrence(db):
    """Deterministically measure a mistake type returning after it was reviewed."""
    reviewed = list(db.execute(
        '''SELECT i.id, i.error_type, i.conversation_id, i.created_at,
                  MIN(r.reviewed_at) reviewed_at
           FROM items i JOIN reviews r ON r.item_id=i.id
           WHERE i.kind='mistake' AND i.deleted=0
             AND i.error_type IS NOT NULL AND i.error_type<>''
           GROUP BY i.id
           ORDER BY reviewed_at'''
    ))
    later_items = list(db.execute(
        '''SELECT id, error_type, conversation_id, created_at
           FROM items
           WHERE kind='mistake' AND deleted=0
             AND error_type IS NOT NULL AND error_type<>''
           ORDER BY created_at, id'''
    ))

    by_type = defaultdict(lambda: {'reviewed': 0, 'recurrent': 0, 'last_at': ''})
    total_reviewed = 0
    total_recurrent = 0
    for row in reviewed:
        reviewed_at = row['reviewed_at'] or ''
        if not reviewed_at:
            continue
        total_reviewed += 1
        info = by_type[row['error_type']]
        info['reviewed'] += 1
        later = [
            item for item in later_items
            if item['id'] != row['id']
            and item['error_type'] == row['error_type']
            and (item['created_at'] or '') > reviewed_at
            and item['conversation_id'] != row['conversation_id']
        ]
        if later:
            total_recurrent += 1
            info['recurrent'] += 1
            info['last_at'] = max(info['last_at'], max(item['created_at'] or '' for item in later))

    rows = []
    for error_type, info in by_type.items():
        rows.append({
            'type': error_type,
            'reviewed': info['reviewed'],
            'recurrent': info['recurrent'],
            'rate': round(info['recurrent'] / info['reviewed'], 3) if info['reviewed'] else 0,
            'last_at': info['last_at'][:10],
        })
    rows.sort(key=lambda item: (-item['recurrent'], -item['reviewed'], item['type']))
    return {
        'reviewed_items': total_reviewed,
        'recurrent_items': total_recurrent,
        'rate': round(total_recurrent / total_reviewed, 3) if total_reviewed else 0,
        'by_type': rows[:8],
    }


def calendar_month(db, month=None):
    """Everything practised in one calendar month, day by day."""
    if month and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        first = date(int(month[:4]), int(month[5:]), 1)
    else:
        first = today().replace(day=1)
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    lo, hi = first.isoformat(), nxt.isoformat()
    days = {}

    def day(key):
        return days.setdefault(key, {'sentences': 0, 'conversations': [], 'reviews': 0, 'grammar': 0})

    for r in db.execute(
        '''SELECT substr(created_at,1,10) d, COUNT(*) n FROM messages
           WHERE role='user' AND created_at>=? AND created_at<? GROUP BY d''', (lo, hi)
    ):
        day(r['d'])['sentences'] = r['n']
    for r in db.execute(
        '''SELECT substr(reviewed_at,1,10) d, COUNT(*) n FROM reviews
           WHERE reviewed_at>=? AND reviewed_at<? GROUP BY d''', (lo, hi)
    ):
        day(r['d'])['reviews'] = r['n']
    for r in db.execute(
        '''SELECT substr(finished_at,1,10) d, COUNT(*) n FROM grammar_sessions
           WHERE finished_at>=? AND finished_at<? GROUP BY d''', (lo, hi)
    ):
        day(r['d'])['grammar'] = r['n']
    for r in db.execute(
        '''SELECT c.id, c.day, c.status, c.difficulty, s.data sdata, d.data ddata,
                  (SELECT COUNT(*) FROM messages WHERE conversation_id=c.id AND role='user') turns
           FROM conversations c JOIN scenarios s ON s.id=c.scenario_id
           LEFT JOIN debriefs d ON d.conversation_id=c.id
           WHERE c.day>=? AND c.day<? ORDER BY c.id''', (lo, hi)
    ):
        if not r['turns'] and r['status'] != 'done':
            continue  # opened but never spoken in: not practice
        sc = json.loads(r['sdata'])
        day(r['day'])['conversations'].append({
            'id': r['id'], 'status': r['status'], 'title': sc.get('title'),
            'title_zh': sc.get('title_zh'), 'category': sc.get('category'),
            'partner': (sc.get('partner') or {}).get('name'), 'turns': r['turns'],
            'difficulty': r['difficulty'], 'episode': sc.get('episode'),
            'scores': json.loads(r['ddata'])['scores'] if r['ddata'] else None,
        })
    starts = [r[0] for r in (
        db.execute("SELECT MIN(created_at) FROM messages WHERE role='user'").fetchone(),
        db.execute('SELECT MIN(reviewed_at) FROM reviews').fetchone(),
        db.execute('SELECT MIN(finished_at) FROM grammar_sessions').fetchone(),
    ) if r[0]]
    practised = [d for d, v in days.items() if v['sentences']]
    return {
        'month': first.strftime('%Y-%m'), 'today': today().isoformat(),
        'first_month': min(starts)[:7] if starts else today().strftime('%Y-%m'),
        'days': days,
        'summary': {
            'practice_days': len(practised),
            'sentences': sum(v['sentences'] for v in days.values()),
            'conversations': sum(
                1 for v in days.values() for c in v['conversations'] if c['status'] == 'done'
            ),
            'reviews': sum(v['reviews'] for v in days.values()),
            'grammar': sum(v['grammar'] for v in days.values()),
        },
    }
