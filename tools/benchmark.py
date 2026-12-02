"""Seed a large practice history and time the API's page endpoints.

Usage (from the repository root):

    apps/api/.venv/bin/python tools/benchmark.py [DATA_DIR] [--days 730]

It plays a few real conversations with the offline demo model to get realistic
rows, copies them back in time for ``--days`` days (about three conversations a
day, with reviews and usage events), then requests every page endpoint five
times and prints the median and maximum time. Re-running with the same
DATA_DIR skips the seeding. Your own data/ folder is never touched.
"""
import argparse
import json
import os
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'apps' / 'api' / 'src'))

DATE_COLUMNS = {'day', 'created_at', 'started_at', 'finished_at', 'due', 'last_review'}
ENDPOINTS = [
    '/api/today', '/api/today/plan?minutes=20', '/api/review', '/api/items',
    '/api/items?q=deadline', '/api/items?q=会议', '/api/stats', '/api/calendar',
    '/api/history', '/api/usage/summary?days=30', '/api/usage/summary?days=0',
    '/api/grammar', '/api/series', '/api/challenges', '/api/settings',
]


def shift(value, days):
    """Move an ISO date or datetime string ``days`` days into the past."""
    if not isinstance(value, str) or len(value) < 10 or value[4:5] != '-':
        return value
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return value
    return (day - timedelta(days=days)).isoformat() + value[10:]


def insert(db, table, row):
    cols = ','.join(row)
    db.execute(f'INSERT INTO {table}({cols}) VALUES ({",".join("?" * len(row))})', list(row.values()))


def play_sample_conversations(client):
    today = client.get('/api/today').json()
    if not today.get('scenarios'):
        client.post('/api/today/generate', json={})
        today = client.get('/api/today').json()
    lines = ['I am agree with you but the deadline is too tight.',
             'Could we moving the meeting to friday?',
             'I think it make sense if we split the work.']
    for scenario in today['scenarios'][:3]:
        cid = client.post('/api/conversations', json={'scenario_id': scenario['id']}).json()['id']
        for line in lines:
            client.post(f'/api/conversations/{cid}/say', json={'text': line})
        client.post(f'/api/conversations/{cid}/finish', json={})
        for _ in range(50):
            if client.get(f'/api/conversations/{cid}').json().get('status') == 'done':
                break
            time.sleep(0.2)


def copy_back_in_time(path, days):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    tables = ('scenarios', 'conversations', 'messages', 'debriefs', 'items')
    base = {t: [dict(r) for r in db.execute(f'SELECT * FROM {t}')] for t in tables}
    ids = {t: db.execute(f'SELECT COALESCE(MAX(id), 0) FROM {t}').fetchone()[0] for t in tables}
    rnd = random.Random(1)
    today = date.today()

    def moved(row, back):
        return {k: (shift(v, back) if k in DATE_COLUMNS else v) for k, v in row.items()}

    for back in range(1, days):
        if rnd.random() < 0.15:
            continue  # rest days
        for conv in base['conversations']:
            scenario = next(s for s in base['scenarios'] if s['id'] == conv['scenario_id'])
            ids['scenarios'] += 1
            insert(db, 'scenarios', {**moved(scenario, back), 'id': ids['scenarios']})
            ids['conversations'] += 1
            cid = ids['conversations']
            insert(db, 'conversations', {**moved(conv, back), 'id': cid, 'scenario_id': ids['scenarios']})
            for msg in (m for m in base['messages'] if m['conversation_id'] == conv['id']):
                ids['messages'] += 1
                insert(db, 'messages', {**moved(msg, back), 'id': ids['messages'], 'conversation_id': cid})
            for deb in (d for d in base['debriefs'] if d['conversation_id'] == conv['id']):
                ids['debriefs'] += 1
                insert(db, 'debriefs', {**moved(deb, back), 'id': ids['debriefs'], 'conversation_id': cid})
            for item in (i for i in base['items'] if i['conversation_id'] == conv['id']):
                ids['items'] += 1
                data = json.loads(item['data'])
                for key in ('original', 'corrected', 'text', 'headword', 'phrase'):
                    if isinstance(data.get(key), str):
                        data[key] += f' #{ids["items"]}'  # keep de-duplication from merging copies
                insert(db, 'items', {
                    **moved(item, back), 'id': ids['items'], 'conversation_id': cid,
                    'data': json.dumps(data, ensure_ascii=False), 'saved': 1,
                    'due': (today + timedelta(days=rnd.randint(-30, 120))).isoformat(),
                    'reps': rnd.randint(0, 8),
                })
                for n in range(rnd.randint(0, 4)):
                    at = datetime.combine(today - timedelta(days=max(0, back - n * 5)), datetime.min.time()).isoformat()
                    db.execute('INSERT INTO reviews(item_id, result, reviewed_at, next_due) VALUES (?,?,?,?)',
                               (ids['items'], rnd.choice(['again', 'hard', 'good', 'good', 'easy']), at, at[:10]))
            for n in range(6):
                at = (datetime.combine(today - timedelta(days=back), datetime.min.time()) + timedelta(minutes=n)).isoformat()
                db.execute(
                    "INSERT INTO usage_events(kind, task, conversation_id, provider, model, prompt_tokens,"
                    " completion_tokens, total_tokens, cost, created_at)"
                    " VALUES ('llm', ?, ?, 'deepseek', 'deepseek-chat', 900, 200, 1100, 0.0012, ?)",
                    (rnd.choice(['chat', 'check', 'debrief']), cid, at))
    db.commit()
    counts = {t: db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
              for t in ('conversations', 'messages', 'items', 'reviews', 'usage_events')}
    db.close()
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('data_dir', nargs='?', help='folder for the generated data (default: a new temp folder)')
    parser.add_argument('--days', type=int, default=730)
    parser.add_argument('--runs', type=int, default=5)
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir or tempfile.mkdtemp(prefix='parley-bench-'))
    if data_dir.resolve() == (REPO / 'data').resolve():
        raise SystemExit('Refusing to benchmark inside your real data/ folder.')
    os.environ['PARLEY_DATA_DIR'] = str(data_dir)

    from fastapi.testclient import TestClient
    from parley.core import config
    from parley.main import app

    with TestClient(app, base_url='http://127.0.0.1') as client:
        db_file = config.USERS / '1' / 'parley.sqlite3'
        if db_file.exists():
            client.post('/api/auth/login', json={'username': 'bench', 'password': 'bench-pass-1'})
        else:
            client.post('/api/auth/register', json={'username': 'bench', 'password': 'bench-pass-1'})
            play_sample_conversations(client)
            counts = copy_back_in_time(db_file, args.days)
            print('seeded', counts, f'{db_file.stat().st_size / 1e6:.1f} MB in {data_dir}')

        history = client.get('/api/history').json()
        rows = history.get('conversations') or history.get('items') or []
        urls = list(ENDPOINTS) + ([f"/api/conversations/{rows[0]['id']}"] if rows else [])
        print(f'{"endpoint":36} {"median ms":>9} {"max ms":>7} {"KB":>6}')
        for url in urls:
            times = []
            for _ in range(args.runs):
                start = time.perf_counter()
                response = client.get(url)
                times.append((time.perf_counter() - start) * 1000)
            print(f'{url:36} {statistics.median(times):9.1f} {max(times):7.1f} '
                  f'{len(response.content) / 1024:6.0f}  {response.status_code}')


if __name__ == '__main__':
    main()
