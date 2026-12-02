"""Practice calendar: per-day activity for one month."""

import json
import re
from datetime import date, timedelta

from parley.db.connection import today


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
