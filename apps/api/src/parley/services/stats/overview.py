"""Headline progress numbers: totals, streaks and the stats page summary."""

import json
import re
from datetime import timedelta

from parley.db.connection import today

from .transfer import transfer_stats
from .trends import (
    _empty_speech,
    _speech_summary_row,
    error_type_trend,
    mastery_stats,
    review_retention,
    speech_stats,
    weekly_report,
)


def streak(days_set):
    d, n = today(), 0
    if d.isoformat() not in days_set:
        d -= timedelta(days=1)
    while d.isoformat() in days_set:
        n += 1
        d -= timedelta(days=1)
    return n


# The progress page charts the latest sessions; the full history can run to
# thousands of rows, so only these are sent (with ``sessions_total``).
RECENT_SESSIONS = 20


def practice_streak(db):
    """Consecutive practice days up to today (or yesterday)."""
    return streak({
        r['d'] for r in db.execute(
            "SELECT DISTINCT substr(created_at,1,10) d FROM messages WHERE role='user'"
        )
    })


def stats(db):
    active = {
        r['d'] for r in db.execute(
            "SELECT DISTINCT substr(created_at,1,10) d FROM messages WHERE role='user'"
        )
    }
    sessions_total = db.execute(
        'SELECT COUNT(*) FROM debriefs d JOIN conversations c ON c.id=d.conversation_id'
    ).fetchone()[0]
    rows = db.execute(
        '''SELECT d.data, d.created_at, c.id cid, s.data sdata FROM debriefs d
           JOIN conversations c ON c.id=d.conversation_id JOIN scenarios s ON s.id=c.scenario_id
           ORDER BY d.created_at DESC, d.id DESC LIMIT ?''', (RECENT_SESSIONS,)
    ).fetchall()[::-1]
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
        'streak': streak(active), 'days': len(active), 'sessions': sessions,
        'sessions_total': sessions_total, 'errors': errors,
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
