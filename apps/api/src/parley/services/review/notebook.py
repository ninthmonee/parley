"""Notebook mutations: create, update, enrich and de-duplicate items."""
from __future__ import annotations

import json
from datetime import timedelta

from parley.content import review_prompts
from parley.core.errors import ApiError
from parley.db.connection import now, today
from parley.providers import llm
from parley.services.catalog import item_row

from .cards import _primary_text, infer_entry_type
from .matching import _text, normalize_text


def _nonempty(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return True


def _unique_values(values, limit=6):
    out, seen = [], set()
    for value in values:
        text = _text(value)
        key = normalize_text(text) or text.lower()
        if text and key and key not in seen:
            seen.add(key)
            out.append(text)
            if limit and len(out) >= limit:
                break
    return out


def _practice_payload(data):
    practice = data.get('practice') if isinstance(data, dict) else None
    return practice if isinstance(practice, dict) else {}


def _practice_answer_values(practice):
    values = []
    if isinstance(practice, dict):
        for key in ('answers', 'accepted', 'alternatives'):
            value = practice.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(value)
        value = _text(practice.get('answer'))
        if value:
            values.append(value)
    return _unique_values(values, limit=6)


def _practice_complete(data):
    practice = _practice_payload(data)
    has_answers = bool(_practice_answer_values(practice))
    return bool(
        _text(practice.get('prompt_zh'))
        and has_answers
        and _text(practice.get('situation_zh'))
    )


def _merge_practice(existing, generated):
    """Preserve an old card's fields and add only what is missing."""
    practice = dict(existing) if isinstance(existing, dict) else {}
    generated = generated if isinstance(generated, dict) else {}
    for key in ('prompt_zh', 'situation_zh'):
        value = _text(generated.get(key))
        if value and not _text(practice.get(key)):
            practice[key] = value
    answers = _unique_values(
        _practice_answer_values(practice) + _practice_answer_values(generated),
        limit=3,
    )
    if answers:
        practice['answers'] = answers
        if not _text(practice.get('answer')):
            practice['answer'] = answers[0]
    return practice


def enrich_item(db, item_id, cfg=None):
    """Fill missing practice fields once for one old card."""
    row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)
    item = item_row(row)
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    if _practice_complete(data):
        return item

    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        raw = llm.complete_json(
            cfg,
            review_prompts.enrich_messages(item),
            temperature=0.4,
            task='review_enrich',
            model=cfg.get('analysis_model') or None,
        )
    except llm.LLMError as err:
        raise ApiError(str(err) or '复习卡补齐失败，请稍后重试。', 502)

    generated = review_prompts.clean_enrich(raw)
    if not any(generated.get(key) for key in ('prompt_zh', 'answers', 'situation_zh')):
        raise ApiError('模型没有返回可用的复习卡内容，请重试。', 502)
    updated = dict(data)
    updated['practice'] = _merge_practice(updated.get('practice'), generated)
    db.execute(
        'UPDATE items SET data=? WHERE id=?',
        (json.dumps(updated, ensure_ascii=False), row['id']),
    )
    return item_row(db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone())


def _item_data(row):
    try:
        value = json.loads(row['data'] or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _item_completeness(data):
    if not isinstance(data, dict):
        return 0
    score = sum(1 for value in data.values() if _nonempty(value))
    practice = _practice_payload(data)
    score += sum(1 for key in ('prompt_zh', 'situation_zh') if _text(practice.get(key)))
    score += min(len(_practice_answer_values(practice)), 3)
    return score


_ANSWER_KEYS = ('answers', 'accepted', 'accepted_answers', 'alternatives')


def _collect_answer_values(data):
    values = []
    if isinstance(data, dict):
        for key in _ANSWER_KEYS:
            value = data.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(value)
    return values


def _merge_item_data(base, extra):
    """Merge non-empty fields and accepted answers without overwriting the survivor."""
    out = dict(base) if isinstance(base, dict) else {}
    extra = extra if isinstance(extra, dict) else {}
    for key, value in extra.items():
        if key == 'practice' or key in _ANSWER_KEYS:
            continue
        if not _nonempty(out.get(key)) and _nonempty(value):
            out[key] = value

    answers = _unique_values(
        _collect_answer_values(out) + _collect_answer_values(extra),
        limit=6,
    )
    if answers:
        out['answers'] = answers

    base_practice = _practice_payload(out)
    extra_practice = _practice_payload(extra)
    if base_practice or extra_practice:
        practice = dict(base_practice)
        for key, value in extra_practice.items():
            if key in _ANSWER_KEYS or key == 'answer':
                continue
            if not _nonempty(practice.get(key)) and _nonempty(value):
                practice[key] = value
        practice_answers = _unique_values(
            _practice_answer_values(base_practice) + _practice_answer_values(extra_practice),
            limit=6,
        )
        if practice_answers:
            practice['answers'] = practice_answers
            if not _text(practice.get('answer')):
                practice['answer'] = practice_answers[0]
        out['practice'] = practice
    return out


def _review_counts(db):
    return {
        row['item_id']: int(row['total'] or 0)
        for row in db.execute(
            'SELECT item_id, COUNT(*) AS total FROM reviews GROUP BY item_id'
        )
    }


def _survivor_rank(entry, counts):
    row, data = entry
    return (
        bool(counts.get(row['id'], 0)),
        bool(row['saved']),
        _item_completeness(data),
        -int(row['id']),
    )


def dedupe_items(db):
    """Merge safe duplicates and return how many rows disappeared."""
    rows = db.execute('SELECT * FROM items WHERE deleted=0 ORDER BY id').fetchall()
    counts = _review_counts(db)
    groups = {}
    for row in rows:
        data = _item_data(row)
        entry_type = row['entry_type'] or infer_entry_type(data)
        text = normalize_text(_primary_text(data, entry_type))
        if not text:
            continue
        groups.setdefault((entry_type, row['kind'], text), []).append((row, data))

    removed = 0
    for entries in groups.values():
        if len(entries) < 2:
            continue
        survivor_row, survivor_data = max(entries, key=lambda entry: _survivor_rank(entry, counts))
        changed = False
        saved = int(survivor_row['saved'] or 0)
        origin = survivor_row['origin']
        conversation_id = survivor_row['conversation_id']
        error_type = survivor_row['error_type']
        due = survivor_row['due']
        for row, data in entries:
            if row['id'] == survivor_row['id']:
                continue
            # A reviewed card cannot be folded into another card without losing its history.
            if counts.get(row['id'], 0):
                continue
            survivor_data = _merge_item_data(survivor_data, data)
            if not saved and int(row['saved'] or 0):
                saved = 1
                due = row['due'] or due
            if row['origin'] == 'user' or int(row['saved'] or 0):
                origin = 'user'
            conversation_id = conversation_id or row['conversation_id']
            error_type = error_type or row['error_type']
            db.execute('UPDATE items SET deleted=1 WHERE id=?', (row['id'],))
            removed += 1
            changed = True
        if changed:
            db.execute(
                '''UPDATE items SET data=?, saved=?, origin=?, conversation_id=?,
                   error_type=?, due=? WHERE id=?''',
                (json.dumps(survivor_data, ensure_ascii=False), saved, origin,
                 conversation_id, error_type, due, survivor_row['id']),
            )

    remaining = db.execute('SELECT COUNT(*) FROM items WHERE deleted=0').fetchone()[0]
    return {'removed': removed, 'remaining': int(remaining)}


def _dedupe_key(entry_type, data, kind=''):
    return entry_type, kind, normalize_text(_primary_text(data, entry_type))


def _infer_kind(data):
    if isinstance(data, dict):
        if data.get('original') or data.get('corrected') or data.get('practice'):
            return 'mistake'
    return 'expression'


def _canonical_row(db, entry_type, kind, data):
    wanted = _dedupe_key(entry_type, data, kind)
    if not wanted[2]:
        return None
    matches = []
    for row in db.execute(
        'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id',
        (entry_type, kind),
    ):
        if _dedupe_key(entry_type, _item_data(row), row['kind']) == wanted:
            matches.append((row, _item_data(row)))
    if not matches:
        return None
    counts = _review_counts(db)
    return max(matches, key=lambda entry: _survivor_rank(entry, counts))[0]


def create_item(db, payload):
    data = payload.get('data')
    if not isinstance(data, dict):
        raise ApiError('data 必须是对象')
    entry_type = payload.get('entry_type')
    if entry_type and entry_type not in ('word', 'sentence'):
        raise ApiError('entry_type 必须是 word / sentence')
    entry_type = infer_entry_type(data, entry_type)
    kind = payload.get('kind') or _infer_kind(data)
    if kind not in ('mistake', 'expression'):
        raise ApiError('kind 必须是 mistake / expression')
    saved_value = payload.get('saved')
    saved = 0 if saved_value is False else 1

    conversation_id = payload.get('conversation_id')
    if conversation_id is not None:
        found = db.execute('SELECT id FROM conversations WHERE id=?', (conversation_id,)).fetchone()
        if not found:
            raise ApiError('对话不存在', 404)

    due = (today() + timedelta(days=1)).isoformat()
    wanted = _dedupe_key(entry_type, data, kind)
    if wanted[2]:
        for row in db.execute(
            'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id',
            (entry_type, kind),
        ):
            existing = _item_data(row)
            if _dedupe_key(entry_type, existing, row['kind']) != wanted:
                continue
            merged = _merge_item_data(existing, data)
            if saved and not row['saved']:
                row_due = due
            else:
                row_due = row['due']
            db.execute(
                '''UPDATE items SET data=?, saved=?, due=?, origin=?, conversation_id=?,
                   error_type=? WHERE id=?''',
                (json.dumps(merged, ensure_ascii=False), max(saved, int(row['saved'] or 0)),
                 row_due, 'user' if saved or row['origin'] == 'user' else row['origin'],
                 row['conversation_id'] or conversation_id,
                 row['error_type'] or (data.get('type') if kind == 'mistake' else None),
                 row['id']),
            )
            dedupe_items(db)
            canonical = _canonical_row(db, entry_type, kind, merged)
            return item_row(canonical or db.execute(
                'SELECT * FROM items WHERE id=?', (row['id'],)
            ).fetchone())

    error_type = data.get('type') if kind == 'mistake' else None
    db.execute(
        '''INSERT INTO items(kind, entry_type, conversation_id, data, error_type, saved,
           due, created_at, origin) VALUES (?,?,?,?,?,?,?,?, 'user')''',
        (kind, entry_type, conversation_id, json.dumps(data, ensure_ascii=False),
         error_type, saved, due, now()),
    )
    dedupe_items(db)
    canonical = _canonical_row(db, entry_type, kind, data)
    if canonical:
        return item_row(canonical)
    return item_row(db.execute(
        'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id DESC LIMIT 1',
        (entry_type, kind),
    ).fetchone())


def dispute_item(db, item_id, reason=''):
    """The learner says a correction was wrong: drop it from review and remember why.

    The item is removed from the queue and the notebook (``deleted=1``) but kept
    with ``data.disputed``, so later live checks and debriefs are told not to
    flag the same thing again. The debrief that produced it is marked too.
    """
    row = db.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
    if not row or row['kind'] != 'mistake':
        raise ApiError('只有纠错条目可以标记为误判', 404)
    data = json.loads(row['data'] or '{}')
    data['disputed'] = {'at': now(), 'reason': str(reason or '')[:200]}
    db.execute('UPDATE items SET data=?, deleted=1 WHERE id=?',
               (json.dumps(data, ensure_ascii=False), row['id']))
    if row['conversation_id']:
        debrief = db.execute('SELECT data FROM debriefs WHERE conversation_id=?',
                             (row['conversation_id'],)).fetchone()
        if debrief:
            report = json.loads(debrief['data'])
            for correction in report.get('corrections') or []:
                if correction.get('original') == data.get('original'):
                    correction['disputed'] = True
            db.execute('UPDATE debriefs SET data=? WHERE conversation_id=?',
                       (json.dumps(report, ensure_ascii=False), row['conversation_id']))
    return {'disputed': True, 'id': row['id']}


def update_item(db, item_id, data):
    row = db.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)
    if 'saved' in data and data['saved'] is not None:
        saved = 1 if data['saved'] else 0
        due = row['due']
        if saved and (not row['saved'] or row['suspended']):
            due = (today() + timedelta(days=1)).isoformat()
        # A deliberate save is user-owned data: later re-debriefs must never
        # replace it, even if the item originally came from an automatic debrief.
        origin = 'user' if saved else row['origin']
        db.execute(
            'UPDATE items SET saved=?, due=?, origin=?, suspended=0 WHERE id=?',
            (saved, due, origin, row['id']),
        )
    if 'deleted' in data and data['deleted'] is not None:
        db.execute('UPDATE items SET deleted=? WHERE id=?', (1 if data['deleted'] else 0, row['id']))
    return item_row(db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone())
