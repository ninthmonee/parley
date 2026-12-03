"""Replay test/trace/steps.json against the real FastAPI app and record every response.

Run on a machine with the API's dependencies (apps/api/.venv):
    apps/api/.venv/bin/python packages/local-api/tools/trace.py
The JavaScript port replays the same steps in test/trace.test.js and must give
the same answers (test/trace/expected.json).
"""
import json
import re
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'apps' / 'api' / 'src'))

from fastapi.testclient import TestClient  # noqa: E402

from parley.core import config  # noqa: E402
from parley.core.config import configure_runtime  # noqa: E402
from parley.db import connection  # noqa: E402
from parley.main import app  # noqa: E402
from parley.services import auth, scenarios  # noqa: E402

CLOCK = {'now': datetime(2026, 12, 1, 9, 0, 0)}
_real_now, _real_today = connection.now, connection.today


def fake_now():
    return CLOCK['now'].isoformat(timespec='seconds')


def fake_today():
    return CLOCK['now'].date()


def patch_clock():
    for name, module in list(sys.modules.items()):
        if not name.startswith('parley') or module is None:
            continue
        if getattr(module, 'now', None) is _real_now:
            module.now = fake_now
        if getattr(module, 'today', None) is _real_today:
            module.today = fake_today


def resolve(value, saved):
    if isinstance(value, str):
        whole = re.fullmatch(r'\$\{([^}]+)\}', value)
        if whole:
            return lookup(whole.group(1), saved)
        return re.sub(r'\$\{([^}]+)\}', lambda m: str(lookup(m.group(1), saved)), value)
    if isinstance(value, list):
        return [resolve(v, saved) for v in value]
    if isinstance(value, dict):
        return {k: resolve(v, saved) for k, v in value.items()}
    return value


def lookup(path, saved):
    name, *parts = path.split('.')
    value = saved[name]
    for part in parts:
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def body_of(res):
    ctype = res.headers.get('content-type', '')
    if 'event-stream' in ctype:
        return [json.loads(chunk[5:]) for chunk in res.text.split('\n\n') if chunk.startswith('data:')]
    if 'json' in ctype:
        return res.json()
    return {'content_type': ctype.split(';')[0], 'bytes': len(res.content)}


def main():
    steps = json.loads((HERE.parent / 'test' / 'trace' / 'steps.json').read_text('utf-8'))
    data_dir = Path(tempfile.mkdtemp(prefix='parley-trace-'))
    configure_runtime(data_dir=str(data_dir))
    connection.reset_ready()
    scenarios.GENERATION_JOBS.clear()
    patch_clock()
    user = auth.create_user('tester', 'secret123', '')
    token = auth.new_session(user)
    client = TestClient(app, base_url='http://127.0.0.1')
    client.cookies.set(config.SESSION_COOKIE, token)
    saved, out = {}, []
    for index, step in enumerate(steps):
        if 'clock' in step:
            CLOCK['now'] = datetime.fromisoformat(step['clock'])
            out.append(None)
            continue
        if 'wait_job' in step:
            job_id = resolve(step['wait_job'], saved)
            for _ in range(200):
                job = client.get(f'/api/jobs/{job_id}').json()
                if job.get('status') in ('done', 'error'):
                    break
                time.sleep(0.05)
            out.append(None)
            continue
        try:
            method, path, body = resolve(step['req'], saved)
        except (KeyError, IndexError, TypeError) as err:
            print('step', index, 'cannot resolve', step['req'], repr(err))
            out.append({'unresolved': True})
            continue
        res = client.request(method, path, json=body) if body is not None else client.request(method, path)
        result = {'status': res.status_code, 'body': body_of(res)}
        if step.get('save'):
            saved[step['save']] = result['body']
        out.append(result)
    target = HERE.parent / 'test' / 'trace' / 'expected.json'
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), 'utf-8')
    print('steps', len(steps), '->', target)


if __name__ == '__main__':
    main()
