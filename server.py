"""Parley — daily scenario rehearsal for English communication.

Run:  python3 server.py   then open http://127.0.0.1:8780
Only the Python standard library is required.
"""
import argparse
import hashlib
import hmac
import secrets
import shutil
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import urlparse

import llm
import prompts
import tts
import grammar
import random
import story

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / 'static'
DB = Path(os.environ.get('PARLEY_DB') or ROOT / 'data' / 'parley.sqlite3')
DATA = DB.parent
CONFIG = DATA / 'config.json'          # shared: model + voice service settings and keys
ACCOUNTS = DATA / 'accounts.sqlite3'   # users and login sessions
USERS = DATA / 'users'                 # one folder per user: parley.sqlite3 + settings.json
INTERVALS = [1, 3, 7, 14, 30, 60]
GEN_LOCKS = {}
GEN_LOCKS_GUARD = threading.Lock()
SESSION_COOKIE = 'parley_session'
SESSION_DAYS = 90

DEFAULT_CONFIG = {
    'provider': 'demo', 'base_url': '', 'api_key': '', 'model': 'demo', 'analysis_model': '',
    'extra': '', 'json_mode': True,
    'profile': {'name': '', 'job': '', 'city': '', 'goals': '', 'interests': ''},
    'level': 'B1', 'daily_work': 3, 'daily_life': 3,
    'live_check': True, 'tts_auto': True, 'voice': '', 'rate': 1.0,
    'listening_mode': 'sometimes', 'listen_first': False, 'onboarded': False, 'brief_open': True,
    'tts_provider': 'deepseek', 'tts_base_url': 'https://api.deepseek.com', 'tts_api_key': '', 'tts_model': '',
    'tts_female': 'stella', 'tts_male': 'tide', 'tts_coach': 'stella', 'tts_tags': True, 'tts_default': 2,
}
TTS_DEFAULT_VERSION = 2  # bump when the default voice engine changes
SECRETS = ('api_key', 'tts_api_key')
# Settings every user on this computer shares (one API account); everything else is per user.
SHARED_KEYS = {'provider', 'base_url', 'api_key', 'model', 'analysis_model', 'extra', 'json_mode',
               'tts_provider', 'tts_base_url', 'tts_api_key', 'tts_model', 'tts_female', 'tts_male', 'tts_coach',
               'tts_tags', 'tts_default'}


# ---------------------------------------------------------------- current user
# Each request is handled on its own thread; the signed-in user is stored per thread.
# With no user set (scripts, tests) the single legacy database and config are used.

_local = threading.local()


def current_user():
    return getattr(_local, 'user', None)


def set_user(user):
    _local.user = user
    if user:
        init_db()


def user_dir(user):
    return USERS / str(user['id'])


def db_path():
    u = current_user()
    return user_dir(u) / 'parley.sqlite3' if u else DB


def user_settings_path():
    u = current_user()
    return user_dir(u) / 'settings.json' if u else None


def gen_lock():
    u = current_user()
    with GEN_LOCKS_GUARD:
        return GEN_LOCKS.setdefault(u['id'] if u else 0, threading.Lock())


# ---------------------------------------------------------------- storage

def today():
    return date.today()


def now():
    return datetime.now().isoformat(timespec='seconds')


@contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    db = sqlite3.connect(db_path(), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        with db:
            yield db
    finally:
        db.close()


_ready = set()


def init_db():
    path = db_path()
    if path in _ready and path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    _ready.add(path)
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS scenarios (
          id INTEGER PRIMARY KEY, day TEXT NOT NULL, category TEXT NOT NULL,
          data TEXT NOT NULL, custom INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations (
          id INTEGER PRIMARY KEY, scenario_id INTEGER NOT NULL REFERENCES scenarios(id),
          day TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
          started_at TEXT NOT NULL, finished_at TEXT);
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
          role TEXT NOT NULL CHECK(role IN ('partner','user')), content TEXT NOT NULL,
          feedback TEXT, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS debriefs (
          id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL UNIQUE REFERENCES conversations(id),
          data TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS items (
          id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('mistake','expression')),
          conversation_id INTEGER REFERENCES conversations(id), data TEXT NOT NULL,
          error_type TEXT, saved INTEGER NOT NULL DEFAULT 1, deleted INTEGER NOT NULL DEFAULT 0,
          stage INTEGER NOT NULL DEFAULT 0, due TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reviews (
          id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
          result TEXT NOT NULL, reviewed_at TEXT NOT NULL, next_due TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS grammar_lessons (
          topic TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS grammar_sessions (
          id INTEGER PRIMARY KEY, topic TEXT NOT NULL, items TEXT NOT NULL, results TEXT NOT NULL DEFAULT '{}',
          score INTEGER, created_at TEXT NOT NULL, finished_at TEXT);
        CREATE TABLE IF NOT EXISTS lookups (
          key TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS series (
          id INTEGER PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS messages_conv ON messages(conversation_id, id);
        CREATE INDEX IF NOT EXISTS items_due ON items(due);
        ''')
        for table, col, decl in (('scenarios', 'series_id', 'INTEGER'), ('scenarios', 'episode_no', 'INTEGER'),
                                 ('scenarios', 'challenge', 'TEXT'), ('conversations', 'difficulty', 'INTEGER'),
                                 ('conversations', 'listening', 'INTEGER NOT NULL DEFAULT 0'), ('grammar_sessions', 'story', 'TEXT'),
                                 ('messages', 'translation', 'TEXT')):
            if col not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {decl}')


def read_json(path):
    try:
        return json.loads(path.read_text('utf-8')) if path and path.exists() else {}
    except ValueError:
        return {}


def load_config():
    """Defaults, then the shared settings file, then (when signed in) this user's own settings."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    personal = user_settings_path()
    saved = read_json(CONFIG)
    if personal:
        saved = {**{k: v for k, v in saved.items() if k in SHARED_KEYS},
                 **{k: v for k, v in read_json(personal).items() if k not in SHARED_KEYS}}
    if not saved:
        return cfg
    profile = {**cfg['profile'], **(saved.get('profile') or {})}
    cfg.update(saved)
    cfg['profile'] = profile
    # Settings saved before DeepSeek became the default voice: move off the old browser default once.
    if saved.get('tts_default', 1) < TTS_DEFAULT_VERSION:
        if saved.get('tts_provider', 'browser') == 'browser':
            cfg.update({k: DEFAULT_CONFIG[k] for k in ('tts_provider', 'tts_base_url', 'tts_model', 'tts_female', 'tts_male', 'tts_coach')})
        cfg['tts_default'] = TTS_DEFAULT_VERSION
    return cfg


def tts_ready(cfg):
    """True when the chosen AI voice can actually be called (otherwise the page falls back to the browser voice)."""
    if cfg.get('tts_provider') == 'browser':
        return False
    try:
        tts._key(cfg)
        return True
    except tts.TTSError:
        return False


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), 'utf-8')
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_config(cfg):
    personal = user_settings_path()
    if not personal:
        return write_json(CONFIG, cfg)
    shared = read_json(CONFIG)
    shared.update({k: v for k, v in cfg.items() if k in SHARED_KEYS})
    write_json(CONFIG, shared)
    write_json(personal, {k: v for k, v in cfg.items() if k not in SHARED_KEYS})


def public_config(cfg):
    out = {k: v for k, v in cfg.items() if k not in SECRETS}
    for name in SECRETS:
        key = cfg.get(name) or ''
        out[name + '_set'] = bool(key)
        out[name + '_hint'] = (key[:3] + '…' + key[-4:]) if len(key) > 10 else ('已填写' if key else '')
    out['presets'] = llm.PRESETS
    out['tts_presets'] = tts.PRESETS
    out['tts_tags_active'] = tags_active(cfg)
    out['tts_ready'] = tts_ready(cfg)
    out['error_types'] = prompts.ERROR_TYPES
    return out


def tags_active(cfg):
    model = (cfg.get('tts_model') or '').lower()
    return cfg.get('tts_provider') == 'elevenlabs' and bool(cfg.get('tts_tags')) and ('v3' in model or 'v4' in model)


def speaker_for(db, cid):
    sc = get_scenario(db, db.execute('SELECT scenario_id FROM conversations WHERE id=?', (cid,)).fetchone()['scenario_id'])
    p = sc['partner']
    return {'kind': 'partner', 'name': p['name'], 'role': p.get('role', ''),
            'gender': p.get('gender') or tts.guess_gender(p['name']), 'voice': p.get('voice', '')}


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def scenario_row(row):
    data = json.loads(row['data'])
    data.update(id=row['id'], day=row['day'], custom=bool(row['custom']))
    keys = row.keys()
    data.update(series_id=row['series_id'] if 'series_id' in keys else None,
                episode_no=row['episode_no'] if 'episode_no' in keys else None,
                challenge=row['challenge'] if 'challenge' in keys else None)
    return data


def new_conversation(db, sc, difficulty=None, listening=None):
    cfg = load_config()
    if difficulty not in (1, 2, 3):
        difficulty = sc.get('difficulty', 2)
    if listening is None:
        mode = cfg.get('listening_mode', 'sometimes')
        listening = mode == 'always' or (mode == 'sometimes' and random.random() < 0.3)
    cur = db.execute('INSERT INTO conversations(scenario_id, day, started_at, difficulty, listening) VALUES (?,?,?,?,?)',
                     (sc['id'], today().isoformat(), now(), difficulty, 1 if listening else 0))
    db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)",
               (cur.lastrowid, sc['opening_line'], now()))
    return cur.lastrowid


def get_scenario(db, sid):
    row = db.execute('SELECT * FROM scenarios WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('场景不存在', 404)
    return scenario_row(row)


def history(db, cid):
    return [dict(r) for r in db.execute(
        'SELECT id, role, content, feedback, translation, created_at FROM messages WHERE conversation_id=? ORDER BY id', (cid,))]


def get_conversation(db, cid):
    row = db.execute('SELECT * FROM conversations WHERE id=?', (cid,)).fetchone()
    if not row:
        raise ApiError('对话不存在', 404)
    conv = dict(row)
    conv['scenario'] = get_scenario(db, row['scenario_id'])
    msgs = history(db, cid)
    for m in msgs:
        m['feedback'] = json.loads(m['feedback']) if m['feedback'] else None
        m['translation'] = json.loads(m['translation']) if m.get('translation') else None
    conv['messages'] = msgs
    d = db.execute('SELECT data FROM debriefs WHERE conversation_id=?', (cid,)).fetchone()
    conv['debrief'] = json.loads(d['data']) if d else None
    if conv['debrief']:
        conv['items'] = [item_row(r) for r in db.execute(
            'SELECT * FROM items WHERE conversation_id=? AND deleted=0 ORDER BY id', (cid,))]
    return conv


def item_row(row):
    item = dict(row)
    item['data'] = json.loads(row['data'])
    item['saved'] = bool(row['saved'])
    return item


# ---------------------------------------------------------------- learning logic

def weak_types(db, days=21, limit=3):
    since = (today() - timedelta(days=days)).isoformat()
    rows = db.execute('''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0
                         AND created_at >= ? GROUP BY error_type ORDER BY n DESC LIMIT ?''', (since, limit))
    return [prompts.ERROR_TYPES.get(r['error_type'], r['error_type']) + f' ({r["error_type"]})' for r in rows]


def generate_scenarios(cfg, custom=None, replace=False, challenge=None):
    lock = gen_lock()
    if not lock.acquire(timeout=1):
        raise ApiError('正在生成中，请稍候', 409)
    try:
        with connect() as db:
            day = today().isoformat()
            avoid = [json.loads(r['data'])['title'] for r in db.execute(
                'SELECT data FROM scenarios ORDER BY id DESC LIMIT 40')]

            weak = weak_types(db)
            studying = [grammar.TOPIC[k]['title_en'] + ' (' + grammar.TOPIC[k]['title_zh'] + ')' for k in studying_topics(db)[:3]]
            if studying:
                weak.append('topics the learner is currently studying, give them natural chances to use these: ' + '; '.join(studying))
        work, life = int(cfg.get('daily_work', 3)), int(cfg.get('daily_life', 3))
        msgs = prompts.scenario_messages(cfg['profile'], cfg.get('level', 'B1'), work, life, weak, avoid, custom)
        raw = llm.complete_json(cfg, msgs, temperature=0.9, task='scenario_custom' if custom else 'scenarios')
        scenarios = [s for s in (prompts.clean_scenario(x) for x in raw.get('scenarios') or []) if s]
        if not scenarios:
            raise ApiError('模型没有返回可用的场景，请重试。', 502)
        with connect() as db:
            if replace and not custom:
                db.execute('''DELETE FROM scenarios WHERE day=? AND custom=0 AND series_id IS NULL AND challenge IS NULL
                              AND id NOT IN (SELECT scenario_id FROM conversations)''', (day,))
            ids = []
            for s in scenarios:
                if challenge:
                    s['difficulty'] = 3
                cur = db.execute('INSERT INTO scenarios(day, category, data, custom, created_at, challenge) VALUES (?,?,?,?,?,?)',
                                 (day, s['category'], json.dumps(s, ensure_ascii=False), 1 if custom and not challenge else 0, now(), challenge))
                ids.append(cur.lastrowid)
        return ids
    finally:
        lock.release()


def topic_scores(db):
    """Per topic: attempts, best and last score from finished grammar sessions (mixed sessions count per item)."""
    out = {}
    for r in db.execute('SELECT * FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id'):
        items, results = json.loads(r['items']), json.loads(r['results'])
        per = {}
        for i, it in enumerate(items):
            res = results.get(str(i))
            if not res:
                continue
            got = {'correct': 1, 'close': 0.5}.get(res['verdict'], 0)
            a = per.setdefault(it['topic'], [0, 0])
            a[0] += got
            a[1] += 1
        for key, (got, total) in per.items():
            pct = round(got / total * 100)
            t = out.setdefault(key, {'attempts': 0, 'best': 0, 'last': 0, 'last_at': ''})
            t['attempts'] += 1
            t['last'] = pct
            t['last_at'] = r['finished_at'][:10]
            if total >= 3:
                t['best'] = max(t['best'], pct)
    return out


def studying_topics(db):
    scores = topic_scores(db)
    since = (today() - timedelta(days=14)).isoformat()
    return [k for k, v in sorted(scores.items(), key=lambda kv: kv[1]['last_at'], reverse=True)
            if v['last_at'] >= since and v['best'] < 80]


def recommended_topics(db, limit=3):
    since = (today() - timedelta(days=30)).isoformat()
    counts = {r['error_type']: r['n'] for r in db.execute(
        '''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0 AND created_at>=? GROUP BY error_type''', (since,))}
    scores = topic_scores(db)
    ranked = []
    for key, t in grammar.TOPIC.items():
        n = sum(counts.get(e, 0) for e in t['error_types'] if e != 'other')
        if n and scores.get(key, {}).get('best', 0) < 80:
            ranked.append((n, key))
    return [k for _, k in sorted(ranked, reverse=True)[:limit]]


def topic_status(score):
    if not score:
        return 'new'
    return 'mastered' if score['best'] >= 80 else 'learning'


def grammar_session(db, sid):
    row = db.execute('SELECT * FROM grammar_sessions WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('练习不存在', 404)
    out = dict(row)
    out['items'] = json.loads(row['items'])
    out['results'] = json.loads(row['results'])
    out['story'] = json.loads(row['story']) if row['story'] else None
    out['topics'] = sorted({i['topic'] for i in out['items']})
    out['title_zh'] = grammar.TOPIC[row['topic']]['title_zh'] if row['topic'] in grammar.TOPIC else '混合练习'
    return out


def series_row(db, sid):
    row = db.execute('SELECT * FROM series WHERE id=?', (sid,)).fetchone()
    if not row:
        raise ApiError('连续剧不存在', 404)
    data = json.loads(row['data'])
    data.update(id=row['id'], status=row['status'], created_at=row['created_at'])
    eps = {}
    for r in db.execute('SELECT * FROM scenarios WHERE series_id=? ORDER BY episode_no, id', (sid,)):
        eps[r['episode_no']] = scenario_row(r)
    recaps = []
    for ep in data['episodes']:
        sc = eps.get(ep['no'])
        ep['scenario_id'] = sc['id'] if sc else None
        ep['conversation'] = None
        if sc:
            conv = db.execute('''SELECT c.id, c.status, d.data FROM conversations c LEFT JOIN debriefs d ON d.conversation_id=c.id
                                 WHERE c.scenario_id=? ORDER BY (c.status='done') DESC, c.id DESC LIMIT 1''', (sc['id'],)).fetchone()
            if conv:
                deb = json.loads(conv['data']) if conv['data'] else None
                ep['conversation'] = {'id': conv['id'], 'status': conv['status'], 'scores': deb['scores'] if deb else None}
                if deb and deb.get('recap_en'):
                    recaps.append((ep['no'], deb['recap_en']))
        ep['state'] = 'done' if ep['conversation'] and ep['conversation']['status'] == 'done' else ('current' if sc else 'locked')
    done = sum(1 for e in data['episodes'] if e['state'] == 'done')
    nxt = next((e for e in data['episodes'] if e['state'] != 'done'), None)
    if nxt and nxt['state'] == 'locked':
        nxt['state'] = 'next'
    data.update(done=done, next=nxt['no'] if nxt else None, recaps=recaps)
    return data


def active_series(db):
    row = db.execute("SELECT id FROM series WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
    return series_row(db, row['id']) if row else None


def good_conversations(db):
    n = 0
    for r in db.execute('SELECT data FROM debriefs'):
        if json.loads(r['data'])['scores']['task'] >= 70:
            n += 1
    return n


def challenges(db):
    good = good_conversations(db)
    out = []
    for key, title, desc, need in story.CHALLENGES:
        best = None
        for r in db.execute('''SELECT d.data FROM scenarios s JOIN conversations c ON c.scenario_id=s.id
                               JOIN debriefs d ON d.conversation_id=c.id WHERE s.challenge=?''', (key,)):
            score = json.loads(r['data'])['scores']['task']
            best = score if best is None else max(best, score)
        out.append({'key': key, 'title_zh': title, 'need': need, 'unlocked': good >= need, 'remaining': max(0, need - good),
                    'best': best, 'cleared': best is not None and best >= 70})
    return out


def schedule(stage, result):
    if result == 'good':
        new_stage = min(stage + 1, len(INTERVALS))
        days = INTERVALS[min(stage, len(INTERVALS) - 1)]
    elif result == 'hard':
        new_stage, days = max(stage - 1, 0), 1
    else:
        new_stage, days = 0, 1
    return new_stage, (today() + timedelta(days=days)).isoformat()


def save_debrief(db, cid, data):
    db.execute('INSERT OR REPLACE INTO debriefs(conversation_id, data, created_at) VALUES (?,?,?)',
               (cid, json.dumps(data, ensure_ascii=False), now()))
    db.execute('DELETE FROM items WHERE conversation_id=? AND id NOT IN (SELECT item_id FROM reviews)', (cid,))
    tomorrow = (today() + timedelta(days=1)).isoformat()
    for c in data['corrections']:
        db.execute('''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                      VALUES ('mistake',?,?,?,1,?,?)''', (cid, json.dumps(c, ensure_ascii=False), c['type'], tomorrow, now()))
    for e in data['expressions']:
        db.execute('''INSERT INTO items(kind, conversation_id, data, saved, due, created_at)
                      VALUES ('expression',?,?,0,?,?)''', (cid, json.dumps(e, ensure_ascii=False), tomorrow, now()))
    db.execute("UPDATE conversations SET status='done', finished_at=? WHERE id=?", (now(), cid))


def streak(days_set):
    d, n = today(), 0
    if d.isoformat() not in days_set:
        d -= timedelta(days=1)
    while d.isoformat() in days_set:
        n += 1
        d -= timedelta(days=1)
    return n


def stats(db):
    active = {r['d'] for r in db.execute(
        "SELECT DISTINCT substr(created_at,1,10) d FROM messages WHERE role='user'")}
    rows = db.execute('''SELECT d.data, d.created_at, c.id cid, s.data sdata FROM debriefs d
                         JOIN conversations c ON c.id=d.conversation_id JOIN scenarios s ON s.id=c.scenario_id
                         ORDER BY d.created_at''').fetchall()
    sessions = []
    for r in rows:
        dd = json.loads(r['data'])
        sessions.append({'conversation_id': r['cid'], 'date': r['created_at'][:10], 'scores': dd['scores'],
                         'category': json.loads(r['sdata'])['category'], 'title': json.loads(r['sdata'])['title']})
    since = (today() - timedelta(days=30)).isoformat()
    errors = {r['error_type']: r['n'] for r in db.execute(
        '''SELECT error_type, COUNT(*) n FROM items WHERE kind='mistake' AND deleted=0 AND created_at>=?
           GROUP BY error_type ORDER BY n DESC''', (since,))}
    activity = {}
    for r in db.execute('''SELECT substr(created_at,1,10) d, COUNT(*) n FROM messages WHERE role='user'
                           AND created_at>=? GROUP BY d''', ((today() - timedelta(days=83)).isoformat(),)):
        activity[r['d']] = r['n']
    words = sum(len(re.findall(r"[A-Za-z']+", r['content'])) for r in db.execute(
        "SELECT content FROM messages WHERE role='user'"))
    reviewed = db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]
    return {'streak': streak(active), 'days': len(active), 'sessions': sessions, 'errors': errors,
            'activity': activity, 'words': words, 'reviewed': reviewed}


def due_items(db, limit=30):
    return [item_row(r) for r in db.execute(
        '''SELECT * FROM items WHERE deleted=0 AND saved=1 AND due<=? ORDER BY due, id LIMIT ?''',
        (today().isoformat(), limit))]


# ---------------------------------------------------------------- API handlers

def body_text(data, key, limit=2000, required=True):
    value = data.get(key, '')
    if not isinstance(value, str):
        raise ApiError(f'{key} 必须是文本')
    value = value.strip()
    if required and not value:
        raise ApiError(f'{key} 不能为空')
    return value[:limit]


def api_get(path, query):
    cfg = load_config()
    with connect() as db:
        if path == '/api/today':
            day = today().isoformat()
            scs = [scenario_row(r) for r in db.execute(
                'SELECT * FROM scenarios WHERE day=? AND series_id IS NULL AND challenge IS NULL ORDER BY custom, id', (day,))]
            conv = {r['scenario_id']: dict(r) for r in db.execute(
                'SELECT id, scenario_id, status FROM conversations WHERE day=? ORDER BY id', (day,))}
            for s in scs:
                c = conv.get(s['id'])
                s['conversation'] = {'id': c['id'], 'status': c['status']} if c else None
            st = stats(db)
            pick = (studying_topics(db) + recommended_topics(db))[:1]
            grammar_pick = {**grammar.TOPIC[pick[0]], 'reason': 'studying' if pick[0] in studying_topics(db) else 'errors'} if pick else None
            ser = active_series(db)
            series_brief = None
            if ser:
                nxt = next((e for e in ser['episodes'] if e['no'] == ser['next']), None)
                series_brief = {'id': ser['id'], 'title_zh': ser['title_zh'], 'title': ser['title'], 'done': ser['done'],
                                'total': len(ser['episodes']), 'next': nxt}
            return {'date': day, 'scenarios': scs, 'due': len(due_items(db, 200)), 'streak': st['streak'], 'grammar': grammar_pick,
                    'series': series_brief, 'challenges': challenges(db),
                    'provider': cfg['provider'], 'profile_set': any(cfg['profile'].values()), 'level': cfg['level']}
        if path == '/api/settings':
            return public_config(cfg)
        if path == '/api/series':
            rows = db.execute('SELECT id FROM series ORDER BY id DESC').fetchall()
            return {'series': [series_row(db, r['id']) for r in rows], 'premises': [{'key': k, 'title_zh': t} for k, t, _ in story.PREMISES]}
        m = re.fullmatch(r'/api/series/(\d+)', path)
        if m:
            return series_row(db, int(m.group(1)))
        if path == '/api/challenges':
            return {'challenges': challenges(db), 'good': good_conversations(db)}
        if path == '/api/grammar':
            scores = topic_scores(db)
            lessons = {r['topic'] for r in db.execute('SELECT topic FROM grammar_lessons')}
            topics = [{**t, **scores.get(k, {'attempts': 0, 'best': 0, 'last': 0, 'last_at': ''}),
                       'status': topic_status(scores.get(k)), 'lesson_ready': k in lessons} for k, t in grammar.TOPIC.items()]
            recent = [grammar_session(db, r['id']) for r in db.execute(
                'SELECT id FROM grammar_sessions WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 8')]
            return {'groups': grammar.GROUPS, 'topics': topics, 'recommended': recommended_topics(db),
                    'studying': studying_topics(db), 'recent': [{k: r[k] for k in ('id', 'topic', 'title_zh', 'score', 'finished_at')} for r in recent]}
        m = re.fullmatch(r'/api/grammar/sessions/(\d+)', path)
        if m:
            return grammar_session(db, int(m.group(1)))
        m = re.fullmatch(r'/api/grammar/(\w+)', path)
        if m and m.group(1) in grammar.TOPIC:
            key = m.group(1)
            row = db.execute('SELECT data FROM grammar_lessons WHERE topic=?', (key,)).fetchone()
            score = topic_scores(db).get(key)
            return {'topic': grammar.TOPIC[key], 'lesson': json.loads(row['data']) if row else None,
                    'score': score, 'status': topic_status(score), 'ex_types': grammar.EX_TYPES}
        m = re.fullmatch(r'/api/conversations/(\d+)', path)
        if m:
            return get_conversation(db, int(m.group(1)))
        if path == '/api/history':
            out = []
            for r in db.execute('''SELECT c.*, s.data sdata, d.data ddata,
                                   (SELECT COUNT(*) FROM messages WHERE conversation_id=c.id AND role='user') turns
                                   FROM conversations c JOIN scenarios s ON s.id=c.scenario_id
                                   LEFT JOIN debriefs d ON d.conversation_id=c.id ORDER BY c.id DESC LIMIT 300'''):
                sc = json.loads(r['sdata'])
                out.append({'id': r['id'], 'day': r['day'], 'status': r['status'], 'turns': r['turns'], 'episode': sc.get('episode'),
                            'difficulty': r['difficulty'],
                            'title': sc['title'], 'title_zh': sc['title_zh'], 'category': sc['category'],
                            'partner': sc['partner'], 'scores': json.loads(r['ddata'])['scores'] if r['ddata'] else None})
            return {'conversations': out}
        if path == '/api/review':
            return {'items': due_items(db), 'total': len(due_items(db, 1000))}
        if path == '/api/items':
            return {'items': [item_row(r) for r in db.execute(
                'SELECT * FROM items WHERE deleted=0 ORDER BY id DESC LIMIT 2000')], 'error_types': prompts.ERROR_TYPES}
        if path == '/api/stats':
            return {**stats(db), 'error_types': prompts.ERROR_TYPES}
    raise ApiError('Not found', 404)


def api_post(path, data):
    cfg = load_config()
    if path == '/api/settings':
        allowed = set(DEFAULT_CONFIG) - {'profile'}
        old_tts = cfg.get('tts_provider')
        for k, v in data.items():
            if k in SECRETS:
                if isinstance(v, str) and v.strip():
                    cfg[k] = v.strip()
            elif k == 'clear_api_key' and v:
                cfg['api_key'] = ''
            elif k == 'clear_tts_api_key' and v:
                cfg['tts_api_key'] = ''
            elif k == 'profile' and isinstance(v, dict):
                cfg['profile'].update({pk: str(pv)[:300] for pk, pv in v.items() if pk in DEFAULT_CONFIG['profile']})
            elif k in allowed:
                cfg[k] = v
        if cfg['provider'] not in llm.PRESETS:
            raise ApiError('未知的服务商')
        if cfg['tts_provider'] not in tts.PRESETS:
            raise ApiError('未知的语音服务')
        if cfg['tts_provider'] != old_tts and not (data.get('tts_api_key') or '').strip():
            cfg['tts_api_key'] = ''  # never send one company's key to another
        try:
            cfg['rate'] = max(0.6, min(1.4, float(cfg.get('rate') or 1)))
        except (TypeError, ValueError):
            cfg['rate'] = 1.0
        if cfg.get('listening_mode') not in ('off', 'sometimes', 'always'):
            cfg['listening_mode'] = 'sometimes'
        if cfg.get('level') not in prompts.LEVELS:
            cfg['level'] = 'B1'
        for k in ('daily_work', 'daily_life'):
            try:
                cfg[k] = max(0, min(5, int(cfg[k])))
            except (TypeError, ValueError):
                cfg[k] = 3
        if cfg['daily_work'] + cfg['daily_life'] == 0:
            cfg['daily_work'] = 1
        if (cfg.get('extra') or '').strip():
            try:
                if not isinstance(json.loads(cfg['extra']), dict):
                    raise ValueError
            except ValueError:
                raise ApiError('“额外请求参数”必须是 JSON 对象，例如 {"thinking": {"type": "disabled"}}')
        save_config(cfg)
        return public_config(cfg)
    if path == '/api/settings/test':
        text = llm.complete(cfg, [{'role': 'user', 'content': 'Reply with exactly: Ready.'}], temperature=0, task='test', timeout=40)
        return {'ok': True, 'reply': text.strip()[:200], 'model': cfg.get('model')}
    if path == '/api/tts/voices':
        try:
            return tts.list_voices(cfg)
        except tts.TTSError as err:
            raise ApiError(str(err), 502)
    m = re.fullmatch(r'/api/grammar/(\w+)/lesson', path)
    if m and m.group(1) in grammar.TOPIC:
        key = m.group(1)
        with connect() as db:
            row = db.execute('SELECT data FROM grammar_lessons WHERE topic=?', (key,)).fetchone()
        if row and not data.get('regenerate'):
            return json.loads(row['data'])
        raw = llm.complete_json(cfg, grammar.lesson_messages(grammar.TOPIC[key], cfg['profile'], cfg['level']),
                                temperature=0.5, task='grammar_lesson', model=cfg.get('analysis_model') or None)
        try:
            lesson = grammar.clean_lesson(raw)
        except ValueError:
            raise ApiError('模型没有返回可用的讲解，请重试。', 502)
        with connect() as db:
            db.execute('INSERT OR REPLACE INTO grammar_lessons(topic, data, created_at) VALUES (?,?,?)',
                       (key, json.dumps(lesson, ensure_ascii=False), now()))
        return lesson
    if path == '/api/grammar/drill':
        key = data.get('topic')
        with connect() as db:
            if key == 'mix':
                keys = (studying_topics(db) + recommended_topics(db))
                keys = list(dict.fromkeys(keys))[:4] or ['articles', 'present_perfect', 'modals_polite']
            elif key in grammar.TOPIC:
                keys = [key]
            else:
                raise ApiError('未知的语法专题')
            recent = []
            for r in db.execute('SELECT items FROM grammar_sessions ORDER BY id DESC LIMIT 6'):
                recent += [i['prompt'] for i in json.loads(r['items'])]
        topics = [grammar.TOPIC[k] for k in keys]
        raw = llm.complete_json(cfg, grammar.exercise_messages(topics, cfg['profile'], cfg['level'], recent),
                                temperature=0.8, task='grammar_drill')
        try:
            items = grammar.clean_items(raw, keys)
        except ValueError:
            raise ApiError('模型没有返回可用的题目，请重试。', 502)
        with connect() as db:
            cur = db.execute('INSERT INTO grammar_sessions(topic, items, created_at, story) VALUES (?,?,?,?)',
                             (key, json.dumps(items, ensure_ascii=False), now(), json.dumps(grammar.clean_story(raw), ensure_ascii=False)))
            return grammar_session(db, cur.lastrowid)
    m = re.fullmatch(r'/api/grammar/sessions/(\d+)/(check|finish)', path)
    if m:
        sid, action = int(m.group(1)), m.group(2)
        with connect() as db:
            sess = grammar_session(db, sid)
        if action == 'finish':
            res = sess['results']
            got = sum({'correct': 1, 'close': 0.5}.get(r['verdict'], 0) for r in res.values())
            score = round(got / max(1, len(sess['items'])) * 100)
            with connect() as db:
                db.execute('UPDATE grammar_sessions SET score=?, finished_at=? WHERE id=?', (score, now(), sid))
                return grammar_session(db, sid)
        try:
            idx = int(data.get('index'))
            item = sess['items'][idx]
        except (TypeError, ValueError, IndexError):
            raise ApiError('题号不对')
        if data.get('skip'):
            answer = ''
            result = {'verdict': 'wrong', 'feedback_zh': '', 'better': item['answers'][0], 'skipped': True}
        else:
            answer = body_text(data, 'answer', 600)
        if data.get('skip'):
            pass
        elif grammar.quick_verdict(item, answer):
            result = {'verdict': 'correct', 'feedback_zh': '完全正确。', 'better': answer}
        else:
            raw = llm.complete_json(cfg, grammar.check_messages(item, answer), temperature=0.2, task='grammar_check', timeout=60)
            result = {'verdict': raw.get('verdict') if raw.get('verdict') in ('correct', 'close', 'wrong') else 'close',
                      'feedback_zh': str(raw.get('feedback_zh') or '')[:500], 'better': str(raw.get('better') or item['answers'][0])[:500]}
        result['answer'] = answer
        with connect() as db:
            sess = grammar_session(db, sid)
            sess['results'][str(idx)] = result
            db.execute('UPDATE grammar_sessions SET results=? WHERE id=?', (json.dumps(sess['results'], ensure_ascii=False), sid))
            if result['verdict'] != 'correct':
                topic = grammar.TOPIC[item['topic']]
                prompt_zh = item['prompt'] if item['type'] in ('translate', 'situation') else f"{item['instruction_zh']}：{item['prompt']}"
                mistake = {'original': answer, 'corrected': result['better'] or item['answers'][0], 'skipped': bool(data.get('skip')),
                           'type': topic['error_types'][0], 'explanation_zh': result['feedback_zh'] or item['explanation_zh'],
                           'practice': {'prompt_zh': prompt_zh, 'answer': item['answers'][0]},
                           'source': 'grammar', 'topic': item['topic'], 'turn': 0}
                db.execute('''INSERT INTO items(kind, data, error_type, saved, due, created_at) VALUES ('mistake',?,?,1,?,?)''',
                           (json.dumps(mistake, ensure_ascii=False), mistake['type'], (today() + timedelta(days=1)).isoformat(), now()))
        return result
    if path == '/api/today/generate':
        ids = generate_scenarios(cfg, replace=bool(data.get('replace')))
        return {'created': len(ids)}
    if path == '/api/scenarios/custom':
        ids = generate_scenarios(cfg, custom=body_text(data, 'description', 1000))
        return {'scenario_id': ids[0]}
    if path == '/api/conversations':
        sid = int(data.get('scenario_id') or 0)
        with connect() as db:
            sc = get_scenario(db, sid)
            existing = db.execute("SELECT id FROM conversations WHERE scenario_id=? AND status='active' ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
            if existing and sc.get('series_id'):
                return {'id': existing['id']}
            return {'id': new_conversation(db, sc, data.get('difficulty'))}
    if path == '/api/series':
        key = data.get('premise_key')
        premise = next((p for k, _, p in story.PREMISES if k == key), None) or body_text(data, 'premise', 600)
        raw = llm.complete_json(cfg, story.series_messages(cfg['profile'], cfg['level'], premise), temperature=0.9,
                                task='series', model=cfg.get('analysis_model') or None, timeout=240)
        try:
            bible = story.clean_series(raw)
        except ValueError:
            raise ApiError('模型没有返回完整的剧集设定，请重试。', 502)
        with connect() as db:
            db.execute("UPDATE series SET status='archived' WHERE status='active'")
            cur = db.execute('INSERT INTO series(data, created_at) VALUES (?,?)', (json.dumps(bible, ensure_ascii=False), now()))
            return series_row(db, cur.lastrowid)
    m = re.fullmatch(r'/api/series/(\d+)/next', path)
    if m:
        sid = int(m.group(1))
        with connect() as db:
            ser = series_row(db, sid)
            if not ser['next']:
                raise ApiError('这一季已经全部完成。')
            ep = next(e for e in ser['episodes'] if e['no'] == ser['next'])
            if ep['scenario_id']:
                return {'scenario_id': ep['scenario_id']}
            weak = weak_types(db)
        raw = llm.complete_json(cfg, story.episode_messages(ser, ep, ser['recaps'], cfg['level'], weak), temperature=0.8, task='episode')
        sc = next((x for x in (prompts.clean_scenario(r) for r in raw.get('scenarios') or []) if x), None)
        if not sc:
            raise ApiError('这一集没有生成出来，请重试。', 502)
        member = story.cast_member(ser, ep['partner'])
        sc['partner'].update({k: member[k] for k in ('name', 'gender', 'role', 'persona_zh', 'voice') if member.get(k)})
        sc['category'] = ep['category']
        sc['memory'] = [r for _, r in ser['recaps']]
        sc['episode'] = {'no': ep['no'], 'title_zh': ep['title_zh'], 'series_title_zh': ser['title_zh']}
        with connect() as db:
            cur = db.execute('''INSERT INTO scenarios(day, category, data, custom, created_at, series_id, episode_no)
                                VALUES (?,?,?,0,?,?,?)''', (today().isoformat(), sc['category'], json.dumps(sc, ensure_ascii=False), now(), sid, ep['no']))
        return {'scenario_id': cur.lastrowid}
    m = re.fullmatch(r'/api/challenges/(\w+)/start', path)
    if m:
        ch = next((c for c in story.CHALLENGES if c[0] == m.group(1)), None)
        if not ch:
            raise ApiError('挑战不存在', 404)
        with connect() as db:
            if good_conversations(db) < ch[3]:
                raise ApiError(f'还没解锁：需要完成 {ch[3]} 场任务分 70 以上的对话。')
        sid = generate_scenarios(cfg, custom=story.challenge_request(ch[2]), challenge=ch[0])[0]
        with connect() as db:
            return {'id': new_conversation(db, get_scenario(db, sid), 3)}

    m = re.fullmatch(r'/api/conversations/(\d+)/(hint|finish|retry)', path)
    if m:
        cid, action = int(m.group(1)), m.group(2)
        with connect() as db:
            conv = get_conversation(db, cid)
        sc, msgs = conv['scenario'], conv['messages']
        if action == 'hint':
            raw = llm.complete_json(cfg, prompts.hint_messages(sc, msgs, str(data.get('draft') or '')[:600]), task='hint')
            options = [{'style': str(o.get('style', ''))[:20], 'en': str(o.get('en', ''))[:300], 'zh': str(o.get('zh', ''))[:300]}
                       for o in (raw.get('options') or []) if isinstance(o, dict) and o.get('en')][:4]
            return {'tip_zh': str(raw.get('tip_zh') or '')[:300], 'options': options}
        if action == 'retry':
            diff = data.get('difficulty') if data.get('difficulty') in (1, 2, 3) else conv.get('difficulty')
            with connect() as db:
                return {'id': new_conversation(db, sc, diff, bool(conv.get('listening')))}
        if not any(x['role'] == 'user' for x in msgs):
            raise ApiError('至少说一句再结束，复盘才有内容。')
        previous = None
        with connect() as db:
            prev = db.execute('''SELECT c.id FROM conversations c JOIN debriefs d ON d.conversation_id=c.id
                                 WHERE c.scenario_id=? AND c.id<? ORDER BY c.id DESC LIMIT 1''', (sc['id'], cid)).fetchone()
            if prev:
                previous = get_conversation(db, prev['id'])
        raw = llm.complete_json(cfg, prompts.debrief_messages(sc, cfg['level'], msgs, previous), temperature=0.3,
                                task='debrief', model=cfg.get('analysis_model') or None, timeout=240)
        data = prompts.clean_debrief(raw)
        if previous:
            data['previous'] = {'conversation_id': previous['id'], 'scores': previous['debrief']['scores'],
                                'difficulty': previous.get('difficulty')}
        else:
            data.pop('progress', None)
        with connect() as db:
            save_debrief(db, cid, data)
            return get_conversation(db, cid)

    m = re.fullmatch(r'/api/messages/(\d+)/check', path)
    if m:
        mid = int(m.group(1))
        with connect() as db:
            row = db.execute('SELECT * FROM messages WHERE id=?', (mid,)).fetchone()
            if not row or row['role'] != 'user':
                raise ApiError('消息不存在', 404)
            conv = get_conversation(db, row['conversation_id'])
            prev = db.execute("SELECT content FROM messages WHERE conversation_id=? AND id<? AND role='partner' ORDER BY id DESC LIMIT 1",
                              (row['conversation_id'], mid)).fetchone()
        raw = llm.complete_json(cfg, prompts.check_messages(conv['scenario'], prev['content'] if prev else '', row['content']),
                                temperature=0.2, task='check', timeout=60)
        fb = {'ok': bool(raw.get('ok')), 'corrected': str(raw.get('corrected') or '')[:600],
              'natural': str(raw.get('natural') or '')[:600], 'note_zh': str(raw.get('note_zh') or '')[:300]}
        with connect() as db:
            db.execute('UPDATE messages SET feedback=? WHERE id=?', (json.dumps(fb, ensure_ascii=False), mid))
        return fb

    m = re.fullmatch(r'/api/messages/(\d+)/translate', path)
    if m:
        mid = int(m.group(1))
        with connect() as db:
            row = db.execute('SELECT * FROM messages WHERE id=?', (mid,)).fetchone()
            if not row:
                raise ApiError('消息不存在', 404)
            if row['translation']:
                return json.loads(row['translation'])
            sc = get_conversation(db, row['conversation_id'])['scenario']
            prev = db.execute('SELECT content FROM messages WHERE conversation_id=? AND id<? ORDER BY id DESC LIMIT 1',
                              (row['conversation_id'], mid)).fetchone()
        raw = llm.complete_json(cfg, prompts.translate_messages(sc, prev['content'] if prev else '', tts.strip_tags(row['content'])),
                                temperature=0.2, task='translate', timeout=60)
        out = {'zh': str(raw.get('zh') or '')[:800], 'note_zh': str(raw.get('note_zh') or '')[:400]}
        with connect() as db:
            db.execute('UPDATE messages SET translation=? WHERE id=?', (json.dumps(out, ensure_ascii=False), mid))
        return out
    if path == '/api/lookup':
        text = body_text(data, 'text', 80)
        context = str(data.get('context') or '')[:600]
        key = (text.lower() + '|' + context.lower())[:700]
        with connect() as db:
            row = db.execute('SELECT data FROM lookups WHERE key=?', (key,)).fetchone()
        if row:
            return json.loads(row['data'])
        raw = llm.complete_json(cfg, prompts.lookup_messages(text, tts.strip_tags(context)), temperature=0.2, task='lookup', timeout=60)
        out = {k: str(raw.get(k) or '')[:400] for k in ('headword', 'ipa', 'pos', 'meaning_zh', 'usage_zh', 'example', 'example_zh')}
        with connect() as db:
            db.execute('INSERT OR REPLACE INTO lookups(key, data, created_at) VALUES (?,?,?)', (key, json.dumps(out, ensure_ascii=False), now()))
        return out
    if path == '/api/review/check':
        with connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (int(data.get('id') or 0),)).fetchone()
        if not row:
            raise ApiError('条目不存在', 404)
        item = item_row(row)
        mode = 'fix' if data.get('mode') == 'fix' else 'produce'
        answer = body_text(data, 'answer', 600)
        raw = llm.complete_json(cfg, prompts.review_check_messages(item, mode, answer), temperature=0.2, task='review_check', timeout=60)
        verdict = raw.get('verdict') if raw.get('verdict') in ('correct', 'close', 'wrong') else 'close'
        return {'verdict': verdict, 'feedback_zh': str(raw.get('feedback_zh') or '')[:500], 'better': str(raw.get('better') or '')[:500]}
    if path == '/api/review/rate':
        result = data.get('result')
        if result not in ('again', 'hard', 'good'):
            raise ApiError('result 必须是 again / hard / good')
        with connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (int(data.get('id') or 0),)).fetchone()
            if not row:
                raise ApiError('条目不存在', 404)
            stage, due = schedule(row['stage'], result)
            db.execute('UPDATE items SET stage=?, due=? WHERE id=?', (stage, due, row['id']))
            db.execute('INSERT INTO reviews(item_id, result, reviewed_at, next_due) VALUES (?,?,?,?)', (row['id'], result, now(), due))
        return {'due': due, 'stage': stage}
    m = re.fullmatch(r'/api/items/(\d+)', path)
    if m:
        with connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=?', (int(m.group(1)),)).fetchone()
            if not row:
                raise ApiError('条目不存在', 404)
            if 'saved' in data:
                saved = 1 if data['saved'] else 0
                due = row['due']
                if saved and not row['saved']:
                    due = (today() + timedelta(days=1)).isoformat()
                db.execute('UPDATE items SET saved=?, due=? WHERE id=?', (saved, due, row['id']))
            if 'deleted' in data:
                db.execute('UPDATE items SET deleted=? WHERE id=?', (1 if data['deleted'] else 0, row['id']))
            return item_row(db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone())
    raise ApiError('Not found', 404)


def stream_reply(handler, cid, text):
    """Save the learner's line, then stream the partner's reply as server-sent events."""
    cfg = load_config()
    with connect() as db:
        conv = get_conversation(db, cid)
        if conv['status'] != 'active':
            raise ApiError('这场对话已经结束。可以选择“再练一次”。')
        cur = db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                         (cid, text, now()))
        user_id = cur.lastrowid
        msgs = history(db, cid)
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Connection', 'close')
    handler.end_headers()

    def emit(obj):
        handler.wfile.write(('data: ' + json.dumps(obj, ensure_ascii=False) + '\n\n').encode('utf-8'))
        handler.wfile.flush()

    emit({'type': 'user', 'id': user_id})
    parts = []
    try:
        for delta in llm.stream(cfg, prompts.roleplay_messages(conv['scenario'], cfg['level'], msgs, tags_active(cfg),
                                                            conv.get('difficulty'), bool(conv.get('listening'))), task='roleplay'):
            parts.append(delta)
            visible = ''.join(parts).replace('[[END]]', '')
            emit({'type': 'delta', 'text': visible})
    except (llm.LLMError, OSError, ValueError) as err:
        emit({'type': 'error', 'message': str(err)})
        return
    reply = ''.join(parts)
    ended = '[[END]]' in reply
    reply = reply.replace('[[END]]', '').strip() or '…'
    with connect() as db:
        cur = db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'partner', ?, ?)",
                         (cid, reply, now()))
    emit({'type': 'done', 'id': cur.lastrowid, 'text': reply, 'ended': ended})


# ---------------------------------------------------------------- accounts

@contextmanager
def accounts():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ACCOUNTS, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL,
              pw_hash TEXT NOT NULL, salt TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (
              token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL);
            ''')
            yield db
    finally:
        db.close()


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), 240_000).hex()


def public_user(row):
    return {'id': row['id'], 'username': row['username'], 'display_name': row['display_name']}


USERNAME_RE = re.compile(r'[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32}')


def adopt_legacy_data(user):
    """The first account takes over practice data saved before accounts existed."""
    target = user_dir(user) / 'parley.sqlite3'
    moved = False
    if DB.exists() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ('', '-wal', '-shm'):
            src = Path(str(DB) + suffix)
            if src.exists():
                shutil.move(str(src), str(target) + suffix)
        moved = True
    legacy = read_json(CONFIG)
    mine = {k: v for k, v in legacy.items() if k not in SHARED_KEYS}
    if mine:
        write_json(user_dir(user) / 'settings.json', mine)
        moved = True
    return moved


def create_user(username, password, display_name=''):
    username = (username or '').strip()
    if not USERNAME_RE.fullmatch(username):
        raise ApiError('用户名需要 2–32 个字符，可以用字母、数字、中文、下划线、点和横线')
    if len(password or '') < 6:
        raise ApiError('密码至少 6 位')
    salt = secrets.token_hex(16)
    with accounts() as db:
        first = db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0
        try:
            cur = db.execute('INSERT INTO users(username, display_name, pw_hash, salt, created_at) VALUES (?,?,?,?,?)',
                             (username, (display_name or '').strip()[:40] or username, hash_password(password, salt), salt, now()))
        except sqlite3.IntegrityError:
            raise ApiError('这个用户名已经有人用了')
        user = public_user(db.execute('SELECT * FROM users WHERE id=?', (cur.lastrowid,)).fetchone())
    user['migrated'] = adopt_legacy_data(user) if first else False
    return user


def check_login(username, password):
    with accounts() as db:
        row = db.execute('SELECT * FROM users WHERE username=?', ((username or '').strip(),)).fetchone()
    if not row or not hmac.compare_digest(row['pw_hash'], hash_password(password or '', row['salt'])):
        raise ApiError('用户名或密码不对', 401)
    return public_user(row)


def new_session(user):
    token = secrets.token_urlsafe(32)
    with accounts() as db:
        db.execute('INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)', (token, user['id'], now()))
    return token


def session_user(token):
    if not token:
        return None
    oldest = (datetime.now() - timedelta(days=SESSION_DAYS)).isoformat(timespec='seconds')
    with accounts() as db:
        row = db.execute('''SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                            WHERE s.token=? AND s.created_at>=?''', (token, oldest)).fetchone()
    return public_user(row) if row else None


def end_session(token):
    with accounts() as db:
        db.execute('DELETE FROM sessions WHERE token=?', (token,))


def has_users():
    with accounts() as db:
        return db.execute('SELECT COUNT(*) FROM users').fetchone()[0] > 0


# ---------------------------------------------------------------- HTTP

TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
         '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.ico': 'image/x-icon'}
STATIC_FILES = {'/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js', '/app.css': 'app.css',
                '/favicon.svg': 'favicon.svg'}


class Handler(BaseHTTPRequestHandler):
    server_version = 'Parley/1.0'

    def log_message(self, fmt, *args):
        if os.environ.get('PARLEY_LOG'):
            super().log_message(fmt, *args)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def send_tts(self, data, preview=False):
        cfg = load_config()
        text = body_text(data, 'text', 1500)
        if preview:
            gender = 'male' if data.get('gender') == 'male' else 'female'
            speaker = {'kind': 'partner', 'name': 'preview-' + gender, 'gender': gender, 'role': 'a colleague',
                       'voice': 'Friendly, natural, mid-30s.'}
        elif data.get('conversation_id'):
            with connect() as db:
                speaker = speaker_for(db, int(data['conversation_id']))
        else:
            speaker = {'kind': 'coach'}
        try:
            audio, mime = tts.cached(cfg, text, speaker, DATA / 'tts-cache')
        except tts.TTSError as err:
            raise ApiError(str(err), 502)
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(audio)))
        self.send_header('Cache-Control', 'private, max-age=86400')
        self.end_headers()
        self.wfile.write(audio)

    def session_token(self):
        jar = SimpleCookie(self.headers.get('Cookie') or '')
        return jar[SESSION_COOKIE].value if SESSION_COOKIE in jar else None

    def send_auth(self, obj, token=None, clear=False):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if token:
            self.send_header('Set-Cookie', f'{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_DAYS * 86400}')
        if clear:
            self.send_header('Set-Cookie', f'{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0')
        self.end_headers()
        self.wfile.write(body)

    def handle_auth(self, path, data):
        if path == '/api/auth/me':
            return self.send_auth({'user': session_user(self.session_token()), 'has_users': has_users()})
        if path == '/api/auth/register':
            user = create_user(data.get('username'), data.get('password'), data.get('display_name'))
            return self.send_auth({'user': user}, token=new_session(user))
        if path == '/api/auth/login':
            user = check_login(data.get('username'), data.get('password'))
            return self.send_auth({'user': user}, token=new_session(user))
        if path == '/api/auth/logout':
            token = self.session_token()
            if token:
                end_session(token)
            return self.send_auth({'ok': True}, clear=True)
        raise ApiError('Not found', 404)

    def sign_in(self):
        """Resolve the signed-in user for this request; False (after replying 401) when there is none."""
        user = session_user(self.session_token())
        if not user:
            self.send_json({'error': '请先登录', 'auth': True}, 401)
            return False
        set_user(user)
        return True

    def local_request(self):
        host = (self.headers.get('Host') or '').split(':')[0]
        if host not in ('127.0.0.1', 'localhost'):
            return False
        origin = self.headers.get('Origin')
        if origin and urlparse(origin).hostname not in ('127.0.0.1', 'localhost'):
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return self.send_json({'error': 'forbidden'}, 403)
        url = urlparse(self.path)
        if url.path == '/api/auth/me':
            return self.handle_auth(url.path, {})
        if url.path.startswith('/api/'):
            if not self.sign_in():
                return
            try:
                return self.serve_api_get(url)
            finally:
                set_user(None)
        return self.serve_static(url)

    def serve_api_get(self, url):
        if url.path == '/api/backup':
            snap = db_path().parent / '.backup.sqlite3'
            dst = sqlite3.connect(snap)
            try:
                with connect() as src:
                    src.backup(dst)
            finally:
                dst.close()
            body = snap.read_bytes()
            snap.unlink(missing_ok=True)
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-sqlite3')
            self.send_header('Content-Disposition', f'attachment; filename="parley-{today().isoformat()}.sqlite3"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if url.path.startswith('/api/'):
            try:
                return self.send_json(api_get(url.path, url.query))
            except ApiError as err:
                return self.send_json({'error': str(err)}, err.status)
        return self.send_json({'error': 'not found'}, 404)

    def serve_static(self, url):
        name = STATIC_FILES.get(url.path)
        if not name:
            return self.send_json({'error': 'not found'}, 404)
        body = (STATIC / name).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', TYPES.get(Path(name).suffix, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.local_request():
            return self.send_json({'error': 'forbidden'}, 403)
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get('Content-Length') or 0)
            if length > 200_000:
                raise ApiError('请求太大')
            data = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(data, dict):
                raise ApiError('请求格式错误')
            if path.startswith('/api/auth/'):
                return self.handle_auth(path, data)
            if not self.sign_in():
                return
            if path in ('/api/tts', '/api/tts/preview'):
                return self.send_tts(data, preview=path.endswith('preview'))
            m = re.fullmatch(r'/api/conversations/(\d+)/say', path)
            if m:
                return stream_reply(self, int(m.group(1)), body_text(data, 'text', 1500))
            return self.send_json(api_post(path, data))
        except ApiError as err:
            return self.send_json({'error': str(err)}, err.status)
        except llm.LLMError as err:
            return self.send_json({'error': str(err)}, 502)
        except ValueError:
            return self.send_json({'error': '请求不是有效的 JSON'}, 400)
        finally:
            set_user(None)


def main():
    parser = argparse.ArgumentParser(description='Parley — English conversation rehearsal')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PARLEY_PORT', 8780)))
    parser.add_argument('--reset-password', metavar='USERNAME', help='set a new password for an account, then exit')
    args = parser.parse_args()
    if args.reset_password:
        import getpass
        password = getpass.getpass(f'{args.reset_password} 的新密码（至少 6 位）：')
        if len(password) < 6:
            raise SystemExit('密码至少 6 位')
        salt = secrets.token_hex(16)
        with accounts() as db:
            cur = db.execute('UPDATE users SET pw_hash=?, salt=? WHERE username=?', (hash_password(password, salt), salt, args.reset_password))
            if not cur.rowcount:
                raise SystemExit('没有这个用户名')
            db.execute('DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username=?)', (args.reset_password,))
        print('密码已更新，所有设备需要重新登录。')
        return
    DATA.mkdir(parents=True, exist_ok=True)  # each user's database is created on first sign-in
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Parley 已启动：http://127.0.0.1:{args.port}  （Ctrl+C 停止）')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止。')


if __name__ == '__main__':
    main()
