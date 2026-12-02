"""Learning transfer: whether fixed errors recur and saved expressions get reused."""

import json
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta

from parley.db.connection import today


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


def reuse_matches(phrases, messages):
    """For each phrase, the messages written after it that contain it.

    ``messages`` must be in time order. Builds an inverted index (word ->
    positions of the messages containing it): a phrase can only occur in a
    message that contains all of its words, so each phrase is checked only
    against the messages holding its rarest word, newer than the phrase.
    """
    postings = defaultdict(list)
    for position, message in enumerate(messages):
        for word in set(message['text'].split()):
            postings[word].append(position)
    times = [message['created_at'] for message in messages]
    result = []
    for item in phrases:
        words = item['phrase'].split()
        rarest = min((postings.get(word, ()) for word in words), key=len) if words else ()
        first_later = bisect_right(times, item['created_at'])
        result.append([
            messages[position] for position in rarest[bisect_left(rarest, first_later):]
            if _phrase_in(item['phrase'], messages[position]['text'])
        ])
    return result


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
    for item, matches in zip(phrases, reuse_matches(phrases, messages)):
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
    # Mistakes of each type in creation order, so "created after the review"
    # is a binary search instead of a scan over every mistake.
    later_by_type = defaultdict(list)
    for item in db.execute(
        '''SELECT id, error_type, conversation_id, created_at
           FROM items
           WHERE kind='mistake' AND deleted=0
             AND error_type IS NOT NULL AND error_type<>''
           ORDER BY created_at, id'''
    ):
        later_by_type[item['error_type']].append(item)
    created_by_type = {
        error_type: [item['created_at'] or '' for item in rows]
        for error_type, rows in later_by_type.items()
    }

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
        same_type = later_by_type.get(row['error_type'], [])
        start = bisect_right(created_by_type.get(row['error_type'], []), reviewed_at)
        # Newest qualifying mistake (if any): walk back from the newest one.
        latest = next((
            item for item in reversed(same_type[start:])
            if item['id'] != row['id'] and item['conversation_id'] != row['conversation_id']
        ), None)
        if latest is not None:
            total_recurrent += 1
            info['recurrent'] += 1
            info['last_at'] = max(info['last_at'], latest['created_at'] or '')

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
