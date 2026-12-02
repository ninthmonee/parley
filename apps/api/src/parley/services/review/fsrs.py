"""FSRS v5 scheduling: stability, difficulty and next due date for one rating."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from parley.db.connection import now, today

from .matching import _clamp


INTERVALS = [1, 3, 7, 14, 30, 60]
RATINGS = ('again', 'hard', 'good', 'easy')
RATING_VALUE = {'again': 1, 'hard': 2, 'good': 3, 'easy': 4}

# FSRS-5 default parameters.  Keeping them in code makes scheduling deterministic
# and avoids adding an optional dependency just for four rating buttons.
FSRS_WEIGHTS = (
    0.40255, 1.18385, 3.173, 15.69105, 7.1949,
    0.5345, 1.4604, 0.0046, 1.54575, 0.1192,
    1.01925, 1.9395, 0.11, 0.29605, 2.2698,
    0.2315, 2.9898, 0.51655, 0.6621,
)
FSRS_DECAY = -0.5
FSRS_FACTOR = 19 / 81
AGAIN_MINUTES = 10
MAX_INTERVAL = 36500
MIN_STABILITY = 0.1
LEECH_THRESHOLD = 8

def _parse_dt(value):
    if not value:
        return None
    text = str(value).strip().replace('Z', '+00:00')
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _now_dt():
    return _parse_dt(now()) or datetime.now()


def _initial_difficulty(rating_value):
    return _clamp(
        FSRS_WEIGHTS[4] - math.exp(FSRS_WEIGHTS[5] * (rating_value - 1)) + 1,
        1.0, 10.0,
    )


def _next_difficulty(difficulty, rating_value):
    difficulty = difficulty - FSRS_WEIGHTS[6] * (rating_value - 3)
    d0_easy = _initial_difficulty(4)
    difficulty = FSRS_WEIGHTS[7] * d0_easy + (1 - FSRS_WEIGHTS[7]) * difficulty
    return _clamp(difficulty, 1.0, 10.0)


def _retrievability(elapsed_days, stability):
    if stability <= 0:
        return 0.0
    return (1 + FSRS_FACTOR * max(0, elapsed_days) / stability) ** FSRS_DECAY


def _short_term_stability(stability, rating_value):
    return max(
        MIN_STABILITY,
        stability * math.exp(FSRS_WEIGHTS[17] * (rating_value - 3 + FSRS_WEIGHTS[18])),
    )


def _next_stability(stability, difficulty, elapsed_days, rating_value, state):
    if rating_value == 1:
        if elapsed_days <= 0 and state in ('learning', 'relearning'):
            return _short_term_stability(stability, rating_value)
        retrievability = _retrievability(elapsed_days, stability)
        value = (
            FSRS_WEIGHTS[11]
            * difficulty ** (-FSRS_WEIGHTS[12])
            * ((stability + 1) ** FSRS_WEIGHTS[13] - 1)
            * math.exp(FSRS_WEIGHTS[14] * (1 - retrievability))
        )
        return max(MIN_STABILITY, value)
    if elapsed_days <= 0 and state in ('learning', 'relearning'):
        return _short_term_stability(stability, rating_value)

    retrievability = _retrievability(elapsed_days, stability)
    hard_penalty = FSRS_WEIGHTS[15] if rating_value == 2 else 1.0
    easy_bonus = FSRS_WEIGHTS[16] if rating_value == 4 else 1.0
    value = stability * (
        1
        + math.exp(FSRS_WEIGHTS[8])
        * (11 - difficulty)
        * stability ** (-FSRS_WEIGHTS[9])
        * (math.exp(FSRS_WEIGHTS[10] * (1 - retrievability)) - 1)
        * hard_penalty
        * easy_bonus
    )
    return max(MIN_STABILITY, value)


def _elapsed_days(item, review_dt):
    last = _parse_dt(item.get('last_review'))
    if not last:
        return 0
    return max(0, (review_dt.date() - last.date()).days)


def _next_state(state, rating):
    if rating == 'again':
        return 'relearning' if state in ('review', 'relearning') else 'learning'
    return 'review'


def _retention_factor(target):
    """Scale intervals so higher desired retention means shorter intervals."""
    try:
        target = _clamp(float(target), 0.8, 0.97)
    except (TypeError, ValueError):
        target = 0.9
    base = 0.9 ** (1 / FSRS_DECAY) - 1
    return (target ** (1 / FSRS_DECAY) - 1) / base


def target_retention(cfg=None):
    try:
        return _clamp(float((cfg or {}).get('fsrs_target_retention', 0.9)), 0.8, 0.97)
    except (TypeError, ValueError):
        return 0.9


def _fsrs_next(item, rating, review_dt=None, target=0.9):
    """Compute one FSRS transition without mutating the database."""
    review_dt = review_dt or _now_dt()
    rating_value = RATING_VALUE[rating]
    state_before = str(item.get('fsrs_state') or 'new')
    stability_before = float(item.get('stability') or 0)
    difficulty_before = float(item.get('difficulty') or 5)
    reps_before = int(item.get('reps') or 0)
    lapses_before = int(item.get('lapses') or 0)
    elapsed = _elapsed_days(item, review_dt)

    if state_before == 'new' or stability_before <= 0:
        stability_after = FSRS_WEIGHTS[rating_value - 1]
        difficulty_after = _initial_difficulty(rating_value)
    else:
        stability_after = _next_stability(
            stability_before, difficulty_before, elapsed, rating_value, state_before,
        )
        difficulty_after = _next_difficulty(difficulty_before, rating_value)

    stability_after = max(MIN_STABILITY, stability_after)
    difficulty_after = _clamp(difficulty_after, 1.0, 10.0)
    state_after = _next_state(state_before, rating)
    if rating == 'again':
        interval_days = 0
        due = (review_dt + timedelta(minutes=AGAIN_MINUTES)).isoformat(timespec='seconds')
    else:
        interval_days = _clamp(
            int(round(stability_after * _retention_factor(target))), 1, MAX_INTERVAL,
        )
        due = (review_dt + timedelta(days=interval_days)).date().isoformat()

    lapses_after = lapses_before + (1 if rating == 'again' and state_before == 'review' else 0)
    return {
        'rating': rating,
        'state_before': state_before,
        'state': state_after,
        'state_after': state_after,
        'stability_before': round(stability_before, 6),
        'stability': round(stability_after, 6),
        'stability_after': round(stability_after, 6),
        'difficulty_before': round(difficulty_before, 6),
        'difficulty': round(difficulty_after, 6),
        'difficulty_after': round(difficulty_after, 6),
        'elapsed_days': elapsed,
        'scheduled_days': interval_days,
        'interval_days': interval_days,
        'due': due,
        'reps': reps_before + 1,
        'lapses': lapses_after,
    }


def preview_ratings(item, review_dt=None, target=0.9):
    """Return the interval/state a card would get for all four ratings."""
    review_dt = review_dt or _now_dt()
    return {rating: _fsrs_next(item, rating, review_dt, target) for rating in RATINGS}


def fsrs_info(item):
    state = str(item.get('fsrs_state') or 'new')
    stability = float(item.get('stability') or 0)
    elapsed = int(item.get('elapsed_days') or 0)
    scheduled = int(item.get('scheduled_days') or 0)
    current_elapsed = _elapsed_days(item, _now_dt()) if item.get('last_review') else elapsed
    return {
        'state': state,
        'stability': round(stability, 6),
        'difficulty': round(float(item.get('difficulty') or 5), 6),
        'reps': int(item.get('reps') or 0),
        'lapses': int(item.get('lapses') or 0),
        'last_review': item.get('last_review'),
        'elapsed_days': elapsed,
        'scheduled_days': scheduled,
        'interval_days': scheduled,
        'due': item.get('due'),
        'retrievability': (
            round(_retrievability(current_elapsed, stability), 4) if stability else 0.0
        ),
    }


def schedule(stage, result):
    """Legacy stage helper kept for existing callers and old tests."""
    if result in ('good', 'easy'):
        new_stage = min(stage + 1, len(INTERVALS))
        days = INTERVALS[min(stage, len(INTERVALS) - 1)]
    elif result == 'hard':
        new_stage, days = max(stage - 1, 0), 1
    else:
        new_stage, days = 0, 1
    return new_stage, (today() + timedelta(days=days)).isoformat()
