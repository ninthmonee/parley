"""The review queue: daily limits, due items, calibration and recording a rating."""
from __future__ import annotations

from datetime import timedelta

from parley.core.errors import ApiError
from parley.db.connection import now, today
from parley.services.catalog import item_row

from .cards import _with_target
from .fsrs import (
    LEECH_THRESHOLD,
    RATINGS,
    _fsrs_next,
    _now_dt,
    fsrs_info,
    preview_ratings,
    schedule,
    target_retention,
)


def review_limits(db, cfg=None):
    """Daily new/review budgets and how much of each has already been used."""
    cfg = cfg if isinstance(cfg, dict) else {}

    def _limit(key, default):
        try:
            return max(0, min(500, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    new_limit = _limit('review_new_limit', 20)
    review_limit = _limit('review_daily_limit', 50)
    start = today().isoformat()
    end = (today() + timedelta(days=1)).isoformat()
    row = db.execute(
        '''SELECT
             SUM(CASE WHEN COALESCE(state_before,'new')='new' THEN 1 ELSE 0 END) new_done,
             SUM(CASE WHEN COALESCE(state_before,'new')<>'new' THEN 1 ELSE 0 END) review_done
           FROM reviews WHERE reviewed_at>=? AND reviewed_at<?''',
        (start, end),
    ).fetchone()
    new_done = int(row['new_done'] or 0)
    review_done = int(row['review_done'] or 0)
    now_value = now()
    due = db.execute(
        '''SELECT
             SUM(CASE WHEN reps=0 THEN 1 ELSE 0 END) new_due,
             SUM(CASE WHEN reps>0 THEN 1 ELSE 0 END) review_due
           FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?''',
        (now_value,),
    ).fetchone()
    new_due = int(due['new_due'] or 0)
    review_due = int(due['review_due'] or 0)
    return {
        'new_limit': new_limit,
        'review_limit': review_limit,
        'new_done_today': new_done,
        'review_done_today': review_done,
        'new_remaining': max(0, new_limit - new_done) if new_limit else None,
        'review_remaining': max(0, review_limit - review_done) if review_limit else None,
        'new_due': new_due,
        'review_due': review_due,
    }


def due_items(db, limit=30, entry_type=None, new_limit=None, review_limit=None,
              target=0.9):
    sql = 'SELECT * FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?'
    params = [now()]
    if entry_type in ('word', 'sentence'):
        sql += ' AND entry_type=?'
        params.append(entry_type)
    sql += ' ORDER BY due, id LIMIT ?'
    fetch = int(limit)
    if new_limit is not None or review_limit is not None:
        fetch = max(fetch, 1000)
    params.append(fetch)
    rows = [item_row(r) for r in db.execute(sql, params)]
    if new_limit is not None or review_limit is not None:
        fresh = [item for item in rows if int(item.get('reps') or 0) == 0]
        review = [item for item in rows if int(item.get('reps') or 0) > 0]
        if new_limit is not None:
            fresh = fresh[:max(0, int(new_limit))]
        if review_limit is not None:
            review = review[:max(0, int(review_limit))]
        rows = sorted(fresh + review, key=lambda item: (item.get('due') or '', item.get('id') or 0))
        rows = rows[:int(limit)]
    return [_with_target(item, target) for item in rows]


def calibration(db, current_target=0.9, days=90):
    """Observe recent retention and suggest a small target-retention adjustment."""
    since = (today() - timedelta(days=days)).isoformat()
    rows = db.execute(
        '''SELECT result FROM reviews
           WHERE reviewed_at>=? AND COALESCE(state_before,'new')<>'new'
           ORDER BY reviewed_at DESC LIMIT 500''',
        (since,),
    ).fetchall()
    samples = len(rows)
    retained = sum(1 for row in rows if row['result'] in ('hard', 'good', 'easy'))
    observed = round(retained / samples, 3) if samples else 0.0
    current = target_retention({'fsrs_target_retention': current_target})
    suggested = current
    note = f'还需要更多复习记录才能校准，目前保持 {round(current * 100)}% 目标保留率。'
    if samples >= 10:
        if observed < 0.8:
            suggested = min(0.95, round(current + 0.02, 2))
            note = f'最近复习保留率约 {round(observed * 100)}%，偏低，建议把目标提高到 {round(suggested * 100)}%。'
        elif observed > 0.95:
            suggested = max(0.8, round(current - 0.02, 2))
            note = f'最近复习保留率约 {round(observed * 100)}%，偏高，可以把目标降到 {round(suggested * 100)}% 以减少复习量。'
        else:
            note = f'最近复习保留率约 {round(observed * 100)}%，当前 {round(current * 100)}% 目标合适。'
    return {
        'samples': samples,
        'observed_rate': observed,
        'current_target': current,
        'suggested_target': suggested,
        'note_zh': note,
    }


def rate_item(db, item_id, result, target=0.9):
    if result not in RATINGS:
        raise ApiError('result 必须是 again / hard / good / easy')
    row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)

    review_dt = _now_dt()
    reviewed_at = review_dt.isoformat(timespec='seconds')
    item = dict(row)
    transition = _fsrs_next(item, result, review_dt, target)
    stage, _ = schedule(int(row['stage'] or 0), result)
    db.execute(
        '''UPDATE items SET stage=?, due=?, stability=?, difficulty=?, reps=?, lapses=?,
           fsrs_state=?, last_review=?, elapsed_days=?, scheduled_days=?, suspended=? WHERE id=?''',
        (stage, transition['due'], transition['stability'], transition['difficulty'],
         transition['reps'], transition['lapses'], transition['state'], reviewed_at,
         transition['elapsed_days'], transition['scheduled_days'],
         1 if transition['lapses'] >= LEECH_THRESHOLD and result == 'again' else row['suspended'],
         row['id']),
    )
    db.execute(
        '''INSERT INTO reviews(item_id, result, reviewed_at, next_due, elapsed_days,
           scheduled_days, stability_before, stability_after, difficulty_before,
           difficulty_after, state_before, state_after)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
        (row['id'], result, reviewed_at, transition['due'], transition['elapsed_days'],
         transition['scheduled_days'], transition['stability_before'],
         transition['stability'], transition['difficulty_before'],
         transition['difficulty'], transition['state_before'], transition['state']),
    )
    updated = db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone()
    updated_item = dict(updated)
    preview = preview_ratings(updated_item, review_dt, target)
    info = fsrs_info(updated_item)
    info['preview'] = preview
    return {
        'id': row['id'],
        'result': result,
        'stage': stage,
        'due': transition['due'],
        'interval_days': transition['interval_days'],
        'state': transition['state'],
        'fsrs_state': transition['state'],
        'stability': transition['stability'],
        'difficulty': transition['difficulty'],
        'reps': transition['reps'],
        'lapses': transition['lapses'],
        'suspended': bool(
            transition['lapses'] >= LEECH_THRESHOLD and result == 'again'
            or row['suspended']
        ),
        'elapsed_days': transition['elapsed_days'],
        'scheduled_days': transition['scheduled_days'],
        'fsrs': info,
        'preview': preview,
    }
