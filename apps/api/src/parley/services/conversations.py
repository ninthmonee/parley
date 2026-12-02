"""Conversation streaming, debriefs and message-level helpers."""
import json
import re
import threading
from contextlib import contextmanager
from datetime import timedelta

from parley.content import prompts
from parley.core.context import current_user, set_user
from parley.core.errors import ApiError
from parley.core.settings import load_config, tags_active
from parley.db.connection import connect, now, today
from parley.providers import llm
from parley.services.catalog import get_conversation, history, new_conversation
from parley.services.context_budget import prepare_history
from parley.services.usage import record_usage

END_MARK = '[[END]]'
FINISHING = set()  # (user id, conversation id) pairs whose debrief is being written
FINISHING_LOCK = threading.Lock()


@contextmanager
def finishing(cid):
    """Only one debrief per conversation at a time; a second request gets a clear answer."""
    user = current_user()
    key = (user['id'] if user else 0, cid)
    with FINISHING_LOCK:
        if key in FINISHING:
            raise ApiError('这场对话正在复盘，请稍候。', 409)
        FINISHING.add(key)
    try:
        yield
    finally:
        with FINISHING_LOCK:
            FINISHING.discard(key)


def is_finishing(cid):
    user = current_user()
    with FINISHING_LOCK:
        return (user['id'] if user else 0, cid) in FINISHING


def finish_conversation(cfg, cid):
    """Write the debrief for one conversation (the slow model call) and save it."""
    with connect() as db:
        conv = get_conversation(db, cid)  # fresh: another request may have finished it a moment ago
    if conv['status'] == 'done' and conv.get('debrief'):
        return conv
    sc, msgs = conv['scenario'], conv['messages']
    previous = None
    with connect() as db:
        prev = db.execute(
            '''SELECT c.id FROM conversations c JOIN debriefs d ON d.conversation_id=c.id
               WHERE c.scenario_id=? AND c.id<? ORDER BY c.id DESC LIMIT 1''', (sc['id'], cid)
        ).fetchone()
        if prev:
            previous = get_conversation(db, prev['id'])
    if previous:
        prev_recent, prev_summary, _ = prepare_history(
            cfg, previous['id'], previous, previous['messages'], 'debrief'
        )
        previous = {**previous, 'messages': prev_recent, 'context_summary': prev_summary}
    recent, summary, _ = prepare_history(cfg, cid, conv, msgs, 'debrief')
    with connect() as db:
        disputed = recent_disputes(db)
    raw = llm.complete_json(
        cfg, prompts.debrief_messages(sc, cfg['level'], recent, previous, summary=summary, disputed=disputed),
        temperature=0.3, task='debrief', model=cfg.get('analysis_model') or None, timeout=240,
    )
    data = prompts.clean_debrief(raw, msgs)
    reconcile_with_live(data, msgs)
    if previous:
        data['previous'] = {
            'conversation_id': previous['id'], 'scores': previous['debrief']['scores'],
            'difficulty': previous.get('difficulty'),
        }
    else:
        data.pop('progress', None)
    with connect() as db:
        save_debrief(db, cid, data)
        return get_conversation(db, cid)


def _norm(text):
    return re.sub(r'[^a-z0-9\' ]+', ' ', str(text or '').lower().replace('’', "'")).split()


def _contains(line, clause):
    """Whether ``clause`` occurs in ``line`` word for word (case and punctuation ignored)."""
    a, b = _norm(line), _norm(clause)
    return bool(b) and any(a[i:i + len(b)] == b for i in range(len(a) - len(b) + 1))


def reconcile_with_live(data, messages):
    """Make the debrief agree with the live checks the learner already saw.

    The live check runs during the conversation and the debrief afterwards, as
    two separate model calls, so they used to disagree. Now:
    * every correction is pinned to the learner's line it quotes (absolute turn
      number, also fixing numbering when early turns were summarised);
    * a live correction the debrief left out is added (``source='live'``);
    * a debrief correction on a line the live check accepted is kept but marked
      ``revises_live`` so the page can say it was missed during the conversation.
    """
    lines = [m for m in messages if m['role'] == 'user']

    def locate(clause):
        for number, message in enumerate(lines, 1):
            if _contains(message['content'], clause):
                return number, message
        return None, None

    covered = set()
    for item in data['corrections']:
        number, message = locate(item['original'])
        if not message:
            item['source'] = 'debrief'
            continue
        item['turn'] = number
        feedback = message.get('feedback') if isinstance(message.get('feedback'), dict) else None
        if feedback is None:
            item['source'] = 'debrief'
        elif feedback.get('ok'):
            item['source'] = 'debrief'
            item['revises_live'] = True
        else:
            item['source'] = 'both'
            covered.add(message['id'])
    for collection in (data['upgrades'], data['tone']):
        for item in collection:
            number, _ = locate(item.get('original') or '')
            if number:
                item['turn'] = number
    for number, message in enumerate(lines, 1):
        feedback = message.get('feedback') if isinstance(message.get('feedback'), dict) else None
        if not feedback or feedback.get('ok') or message['id'] in covered:
            continue
        corrected = str(feedback.get('corrected') or '').strip()
        if not corrected or _norm(corrected) == _norm(message['content']):
            continue  # only flagged as unnatural; that belongs to "upgrades", not grammar
        data['corrections'].append({
            'turn': number, 'original': message['content'][:600], 'corrected': corrected[:600],
            'type': 'other', 'explanation_zh': str(feedback.get('note_zh') or '对话中即时纠错指出的问题。')[:600],
            'practice': {'prompt_zh': '', 'answer': '', 'answers': [], 'situation_zh': ''},
            'source': 'live',
        })
    data['corrections'].sort(key=lambda item: item.get('turn') or 0)
    del data['corrections'][12:]
    return data


def recent_disputes(db, limit=8):
    """Corrections the learner marked as wrong, newest first (fed back to the model)."""
    out = []
    for row in db.execute(
        '''SELECT data FROM items WHERE kind='mistake' AND json_extract(data, '$.disputed') IS NOT NULL
           ORDER BY id DESC LIMIT ?''', (limit,)
    ):
        data = json.loads(row['data'])
        if data.get('original') and data.get('corrected'):
            out.append({'original': data['original'], 'corrected': data['corrected']})
    return out


def save_debrief(db, cid, data):
    db.execute(
        'INSERT OR REPLACE INTO debriefs(conversation_id, data, created_at) VALUES (?,?,?)',
        (cid, json.dumps(data, ensure_ascii=False), now()),
    )
    # Only automatic debrief entries are replaced. Reviewed items and items the learner
    # created/saved elsewhere (origin != 'debrief') are never removed by a re-debrief.
    db.execute(
        '''DELETE FROM items WHERE conversation_id=? AND COALESCE(origin, 'debrief')='debrief'
           AND saved=0 AND id NOT IN (SELECT item_id FROM reviews)''', (cid,)
    )
    existing = set()
    for row in db.execute(
        'SELECT kind, data FROM items WHERE conversation_id=? AND deleted=0', (cid,)
    ):
        entry = json.loads(row['data'])
        key = entry.get('original') if row['kind'] == 'mistake' else entry.get('en')
        if key:
            existing.add((row['kind'], str(key).strip().lower()))
    tomorrow = (today() + timedelta(days=1)).isoformat()
    for c in data['corrections']:
        if ('mistake', str(c.get('original') or '').strip().lower()) in existing:
            continue
        db.execute(
            '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at, origin)
               VALUES ('mistake',?,?,?,1,?,?, 'debrief')''',
            (cid, json.dumps(c, ensure_ascii=False), c['type'], tomorrow, now()),
        )
    for e in data['expressions']:
        if ('expression', str(e.get('en') or '').strip().lower()) in existing:
            continue
        db.execute(
            '''INSERT INTO items(kind, conversation_id, data, saved, due, created_at, origin)
               VALUES ('expression',?,?,0,?,?, 'debrief')''',
            (cid, json.dumps(e, ensure_ascii=False), tomorrow, now()),
        )
    db.execute("UPDATE conversations SET status='done', finished_at=? WHERE id=?", (now(), cid))


def visible_reply(raw, final=False):
    """Text of the partner's reply that is safe to show, without the end marker."""
    text = raw.replace(END_MARK, '')
    if not final:
        for n in range(len(END_MARK) - 1, 0, -1):
            if text.endswith(END_MARK[:n]):
                return text[:-n]
    return text


def _drop_user_line(user_id):
    with connect() as db:
        db.execute('DELETE FROM messages WHERE id=?', (user_id,))


def _stream_impl(cid, conv, msgs, user_id, cfg, state, summary=None):
    parts, sent = [], 0
    try:
        yield {'type': 'user', 'id': user_id}
        with llm.capture_usage(lambda event: record_usage(event, cid)):
            deltas = llm.stream(
                cfg,
                prompts.roleplay_messages(
                    conv['scenario'], cfg['level'], msgs, tags_active(cfg),
                    conv.get('difficulty'), bool(conv.get('listening')), summary,
                ),
                task='roleplay',
            )
            try:
                for delta in deltas:
                    parts.append(delta)
                    visible = visible_reply(''.join(parts))
                    if len(visible) > sent:
                        yield {'type': 'delta', 'delta': visible[sent:]}
                        sent = len(visible)
            finally:
                deltas.close()
    except GeneratorExit:
        # The consumer stopped iterating (browser left, request cancelled): forget the
        # half-finished turn so the learner can simply say it again.
        _drop_user_line(user_id)
        raise
    except (llm.LLMError, OSError, ValueError) as err:
        _drop_user_line(user_id)
        yield {'type': 'error', 'message': str(err), 'user_id': user_id,
               'code': getattr(err, 'code', 'llm_failed')}
        return
    raw = ''.join(parts)
    reply = visible_reply(raw, final=True).strip() or '…'
    with connect() as db:
        cur = db.execute(
            "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)",
            (cid, reply, now()),
        )
    state['preserved'] = True
    yield {'type': 'done', 'id': cur.lastrowid, 'text': reply, 'ended': END_MARK in raw}


def _stream_events(cid, conv, msgs, user_id, cfg, user, state, summary=None):
    """Keep the per-user DB context even if the response iterator runs elsewhere."""
    previous = current_user()
    changed = bool(user) and (not previous or previous.get('id') != user.get('id'))
    if changed:
        set_user(user)
    try:
        yield from _stream_impl(cid, conv, msgs, user_id, cfg, state, summary)
    finally:
        if changed:
            set_user(previous)


class ReplyStream:
    """Iterator wrapper that rolls back an unsaved learner line on disconnect.

    Starlette may close a response iterator before its first ``next()`` when the
    browser goes away; a bare generator would never run its cleanup in that case.
    """

    def __init__(self, events, user_id, state, user=None):
        self._events = events
        self._user_id = user_id
        self._state = state
        self._user = user
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self):
        try:
            return next(self._events)
        except StopIteration:
            self._closed = True
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            try:
                self._events.close()
            except Exception:
                pass
        finally:
            if not self._state.get('preserved'):
                previous = current_user()
                changed = bool(self._user) and (
                    not previous or previous.get('id') != self._user.get('id')
                )
                if changed:
                    set_user(self._user)
                try:
                    _drop_user_line(self._user_id)
                except Exception:
                    pass
                finally:
                    if changed:
                        set_user(previous)


def prepare_stream(cid, text):
    """Validate and persist the learner's line, then return the reply event iterator.

    Validation happens immediately (so the HTTP layer can return 409/400 before
    starting a stream). Events are dicts: user, delta, done, error.
    """
    cfg = load_config()
    user = current_user()
    with connect() as db:
        conv = get_conversation(db, cid)
        if conv['status'] != 'active':
            raise ApiError('这场对话已经结束。可以选择“再练一次”。')
        if is_finishing(cid):
            raise ApiError('这场对话正在复盘，不能再继续说了。', 409)
        cur = db.execute(
            "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
            (cid, text, now()),
        )
        user_id = cur.lastrowid
        msgs = history(db, cid)
    recent, summary, _ = prepare_history(cfg, cid, conv, msgs, 'roleplay')
    state = {'preserved': False}
    return ReplyStream(
        _stream_events(cid, conv, recent, user_id, cfg, user, state, summary), user_id, state, user
    )


start_stream = prepare_stream


def hint(cfg, cid, draft=''):
    with connect() as db:
        conv = get_conversation(db, cid)
    sc, msgs = conv['scenario'], conv['messages']
    recent, summary, _ = prepare_history(cfg, cid, conv, msgs, 'hint', summarize=False)
    raw = llm.complete_json(
        cfg, prompts.hint_messages(sc, recent, str(draft or '')[:600], summary), task='hint'
    )
    options = [
        {
            'style': str(o.get('style', ''))[:20], 'en': str(o.get('en', ''))[:300],
            'zh': str(o.get('zh', ''))[:300],
        }
        for o in (raw.get('options') or []) if isinstance(o, dict) and o.get('en')
    ][:4]
    return {'tip_zh': str(raw.get('tip_zh') or '')[:300], 'options': options}


def retry(cfg, cid, difficulty=None):
    with connect() as db:
        conv = get_conversation(db, cid)
        diff = difficulty if difficulty in (1, 2, 3) else conv.get('difficulty')
        return {'id': new_conversation(db, conv['scenario'], diff, bool(conv.get('listening')))}


def request_finish(cfg, cid):
    with connect() as db:
        conv = get_conversation(db, cid)
    if conv['status'] == 'done' and conv.get('debrief'):
        return conv
    if not any(x['role'] == 'user' for x in conv['messages']):
        raise ApiError('至少说一句再结束，复盘才有内容。')
    with finishing(cid):
        return finish_conversation(cfg, cid)


def check_message(cfg, mid):
    with connect() as db:
        row = db.execute('SELECT * FROM messages WHERE id=?', (mid,)).fetchone()
        if not row or row['role'] != 'user':
            raise ApiError('消息不存在', 404)
        conv = get_conversation(db, row['conversation_id'])
        prev = db.execute(
            '''SELECT content FROM messages WHERE conversation_id=? AND id<? AND role='partner'
               ORDER BY id DESC LIMIT 1''', (row['conversation_id'], mid)
        ).fetchone()
        disputed = recent_disputes(db)
    raw = llm.complete_json(
        cfg,
        prompts.check_messages(conv['scenario'], prev['content'] if prev else '', row['content'], disputed),
        temperature=0.2, task='check', timeout=60,
    )
    fb = {
        'ok': bool(raw.get('ok')), 'corrected': str(raw.get('corrected') or '')[:600],
        'natural': str(raw.get('natural') or '')[:600],
        'note_zh': str(raw.get('note_zh') or '')[:300],
    }
    with connect() as db:
        db.execute(
            'UPDATE messages SET feedback=? WHERE id=?',
            (json.dumps(fb, ensure_ascii=False), mid),
        )
    return fb


def translate_message(cfg, mid):
    with connect() as db:
        row = db.execute('SELECT * FROM messages WHERE id=?', (mid,)).fetchone()
        if not row:
            raise ApiError('消息不存在', 404)
        if row['translation']:
            return json.loads(row['translation'])
        conv = get_conversation(db, row['conversation_id'])
        prev = db.execute(
            '''SELECT content FROM messages WHERE conversation_id=? AND id<?
               ORDER BY id DESC LIMIT 1''', (row['conversation_id'], mid)
        ).fetchone()
    from parley.providers import tts
    raw = llm.complete_json(
        cfg,
        prompts.translate_messages(
            conv['scenario'], prev['content'] if prev else '', tts.strip_tags(row['content'])
        ),
        temperature=0.2, task='translate', timeout=60,
    )
    out = {'zh': str(raw.get('zh') or '')[:800], 'note_zh': str(raw.get('note_zh') or '')[:400]}
    with connect() as db:
        db.execute(
            'UPDATE messages SET translation=? WHERE id=?',
            (json.dumps(out, ensure_ascii=False), mid),
        )
    return out


def _body_text(data, key, limit=2000, required=True):
    value = data.get(key, '')
    if not isinstance(value, str):
        raise ApiError(f'{key} 必须是文本')
    value = value.strip()
    if required and not value:
        raise ApiError(f'{key} 不能为空')
    return value[:limit]


def lookup(cfg, text, context=''):
    from parley.providers import tts

    text = _body_text({'text': text}, 'text', 80)
    context = str(context or '')[:600]
    key = (text.lower() + '|' + context.lower())[:700]
    with connect() as db:
        row = db.execute('SELECT data FROM lookups WHERE key=?', (key,)).fetchone()
    if row:
        return json.loads(row['data'])
    raw = llm.complete_json(
        cfg, prompts.lookup_messages(text, tts.strip_tags(context)),
        temperature=0.2, task='lookup', timeout=60,
    )
    out = {
        k: str(raw.get(k) or '')[:400]
        for k in ('headword', 'ipa', 'pos', 'meaning_zh', 'usage_zh', 'example', 'example_zh')
    }
    with connect() as db:
        db.execute(
            'INSERT OR REPLACE INTO lookups(key, data, created_at) VALUES (?,?,?)',
            (key, json.dumps(out, ensure_ascii=False), now()),
        )
    return out
