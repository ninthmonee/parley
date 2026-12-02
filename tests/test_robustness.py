"""Regression tests: user context in helper threads, streaming when the browser leaves,
backups, expired sessions and static-file caching."""
import gzip
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('PARLEY_DB', os.path.join(tempfile.mkdtemp(), 'test.sqlite3'))
import server, llm  # noqa: E402
from test_server import use_data_dir, restore_data_dir  # noqa: E402


def usage_rows(path):
    if not Path(path).exists():
        return 0
    db = sqlite3.connect(path)
    try:
        return db.execute('SELECT COUNT(*) FROM usage_events').fetchone()[0]
    finally:
        db.close()


class FakeHandler:
    """Stands in for the HTTP handler; the 'browser' goes away after `alive` writes."""

    def __init__(self, alive=10_000):
        self.alive, self.chunks = alive, []

        class Out(io.RawIOBase):
            def write(inner, b):
                if self.alive <= 0:
                    raise BrokenPipeError(32, 'Broken pipe')
                self.alive -= 1
                self.chunks.append(bytes(b))
                return len(b)
        self.wfile = Out()

    def send_response(self, *_):
        pass

    def send_header(self, *_):
        pass

    def end_headers(self):
        pass

    def events(self):
        raw = b''.join(self.chunks).decode()
        return [json.loads(p[5:]) for p in raw.split('\n\n') if p.startswith('data:')]


class RobustnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = use_data_dir(tempfile.mkdtemp())
        cls.user = server.create_user('robust', 'secret123')
        cls.token = server.new_session(cls.user)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        restore_data_dir(cls.old)

    def setUp(self):
        server.set_user(self.user)

    def tearDown(self):
        server.set_user(None)

    def new_conversation(self):
        if not server.api_get('/api/today', '')['scenarios']:
            server.api_post('/api/today/generate', {})
        sid = server.api_get('/api/today', '')['scenarios'][0]['id']
        return server.api_post('/api/conversations', {'scenario_id': sid})['id']

    def message_count(self, cid):
        with server.connect() as db:
            return db.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=?', (cid,)).fetchone()[0]

    # ---------------------------------------------------------------- user context

    def test_user_is_visible_in_copied_context_threads(self):
        """Parallel scenario generation runs in a thread pool; usage must land in the user's own database."""
        with ThreadPoolExecutor(max_workers=1) as pool:
            import contextvars
            seen = pool.submit(contextvars.copy_context().run, server.current_user).result()
        self.assertEqual(seen and seen['id'], self.user['id'])

    def test_parallel_generation_usage_goes_to_user_db(self):
        real = llm.complete_json
        calls = []

        def fake(cfg, msgs, **kw):
            calls.append(kw.get('task'))
            llm._report(cfg, kw.get('task'), 'm', usage={'prompt_tokens': 10, 'completion_tokens': 5})
            return {'scenarios': []}
        llm.complete_json = fake
        before_user, before_legacy = usage_rows(server.db_path()), usage_rows(server.DB)
        try:
            with llm.capture_usage(lambda e: server.record_usage(e, None)):
                with self.assertRaises(server.ApiError):
                    server.generate_scenarios(server.load_config())
        finally:
            llm.complete_json = real
        self.assertEqual(len(calls), 3)  # two parallel batches, then the single-call fallback
        self.assertEqual(usage_rows(server.db_path()) - before_user, 3)
        self.assertEqual(usage_rows(server.DB), before_legacy)

    # ---------------------------------------------------------------- streaming

    def test_visible_reply_never_shows_part_of_the_end_marker(self):
        self.assertEqual(server.visible_reply('Bye then. [['), 'Bye then. ')
        self.assertEqual(server.visible_reply('Bye then. [[EN'), 'Bye then. ')
        self.assertEqual(server.visible_reply('Bye then. [[END]]'), 'Bye then. ')
        self.assertEqual(server.visible_reply('a [b'), 'a [b')
        self.assertEqual(server.visible_reply('Bye [[', final=True), 'Bye [[')

    def test_stream_sends_deltas_that_add_up_to_the_reply(self):
        real = llm.stream

        def fake(cfg, msgs, **kw):
            yield from ['Fine, ', "let's wrap ", 'up. [', '[EN', 'D]]']
        llm.stream = fake
        try:
            cid = self.new_conversation()
            h = FakeHandler()
            server.stream_reply(h, cid, 'Thanks, see you.')
        finally:
            llm.stream = real
        ev = h.events()
        self.assertEqual(ev[0]['type'], 'user')
        done = ev[-1]
        self.assertEqual(done['type'], 'done')
        self.assertTrue(done['ended'])
        joined = ''.join(e['delta'] for e in ev if e['type'] == 'delta')
        self.assertNotIn('[', joined)
        self.assertEqual(joined.strip(), done['text'])
        self.assertEqual(done['text'], "Fine, let's wrap up.")

    def test_browser_leaving_mid_stream_is_handled_quietly(self):
        real = llm.stream
        closed = []

        def fake(cfg, msgs, **kw):
            try:
                for w in ['one ', 'two ', 'three ', 'four ']:
                    yield w
            finally:
                closed.append(True)
        llm.stream = fake
        try:
            cid = self.new_conversation()
            before = self.message_count(cid)
            h = FakeHandler(alive=2)  # the 'user' event and one delta get through, then the pipe breaks
            server.stream_reply(h, cid, 'Hello?')  # must not raise
        finally:
            llm.stream = real
        self.assertEqual(closed, [True])  # provider stream closed right away
        self.assertEqual(self.message_count(cid), before)  # half-finished turn removed

    def test_browser_leaving_before_done_keeps_the_saved_reply(self):
        real = llm.stream
        llm.stream = lambda cfg, msgs, **kw: (w for w in ['All good.'])
        try:
            cid = self.new_conversation()
            before = self.message_count(cid)
            h = FakeHandler(alive=2)  # 'user' + the delta; the 'done' write fails
            server.stream_reply(h, cid, 'Is it ok?')
        finally:
            llm.stream = real
        self.assertEqual(self.message_count(cid), before + 2)

    def test_stopped_stream_still_records_usage(self):
        events = []

        class Resp:
            headers = {'Content-Type': 'text/event-stream'}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                for w in ['Hi', ' there', ' friend']:
                    yield ('data: ' + json.dumps({'choices': [{'delta': {'content': w}}]}) + '\n').encode()

        real = llm._request
        llm._request = lambda cfg, body, timeout: Resp()
        try:
            cfg = {'provider': 'openai', 'base_url': 'https://example.invalid/v1', 'api_key': 'k', 'model': 'm'}
            with llm.capture_usage(events.append):
                gen = llm.stream(cfg, [{'role': 'user', 'content': 'hello'}], task='roleplay')
                next(gen)
                gen.close()
        finally:
            llm._request = real
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]['estimated'])

    # ---------------------------------------------------------------- backup and sessions

    def get(self, path, headers=None):
        req = urllib.request.Request(f'http://127.0.0.1:{self.port}{path}',
                                     headers={'Cookie': f'{server.SESSION_COOKIE}={self.token}', **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_concurrent_backups_are_complete_and_leave_no_files(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.get('/api/backup'), range(4)))
        for status, _, body in results:
            self.assertEqual(status, 200)
            self.assertTrue(body.startswith(b'SQLite format 3'))
        folder = server.user_dir(self.user)
        self.assertEqual(list(folder.glob('.backup*')), [])

    def test_expired_sessions_are_pruned(self):
        with server.accounts() as db:
            db.execute("INSERT INTO sessions(token, user_id, created_at) VALUES ('old-token', ?, '2000-01-01T00:00:00')",
                       (self.user['id'],))
        self.assertGreaterEqual(server.prune_sessions(), 1)
        with server.accounts() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sessions WHERE token='old-token'").fetchone())
            self.assertIsNotNone(db.execute('SELECT 1 FROM sessions WHERE token=?', (self.token,)).fetchone())

    # ---------------------------------------------------------------- static files

    def test_static_files_use_etag_and_gzip(self):
        status, headers, body = self.get('/app.css', {'Accept-Encoding': 'gzip'})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Content-Encoding'), 'gzip')
        self.assertEqual(gzip.decompress(body), (server.STATIC / 'app.css').read_bytes())
        status, _, body = self.get('/app.css', {'If-None-Match': headers['ETag']})
        self.assertEqual(status, 304)
        self.assertEqual(body, b'')

    def test_fonts_are_served_and_cached_for_good(self):
        fonts = sorted((server.STATIC / 'fonts').glob('*.woff'))
        self.assertTrue(fonts)
        for font in fonts:
            self.assertIn(f'fonts/{font.name}', (server.STATIC / 'app.css').read_text('utf-8'))
        status, headers, body = self.get('/fonts/' + fonts[0].name)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'font/woff')
        self.assertIn('immutable', headers['Cache-Control'])
        self.assertEqual(body, fonts[0].read_bytes())
        self.assertEqual(self.get('/fonts/missing.woff')[0], 404)
        self.assertEqual(self.get('/fonts/..%2fapp.js')[0], 404)

    # ---------------------------------------------------------------- API keys per service

    def test_switching_provider_never_reuses_another_companys_key(self):
        save = lambda d: server.api_post('/api/settings', d)
        save({'provider': 'deepseek', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-chat',
              'api_key': 'sk-deepseek-1234567890'})
        out = save({'provider': 'openai', 'base_url': 'https://api.openai.com/v1', 'model': 'gpt-4o-mini'})
        self.assertFalse(out['api_key_set'])
        self.assertEqual(server.load_config()['api_key'], '')
        save({'api_key': 'sk-openai-0987654321'})
        self.assertEqual(server.load_config()['api_key'], 'sk-openai-0987654321')
        out = save({'provider': 'deepseek', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-chat'})
        self.assertTrue(out['api_key_set'])  # switching back finds the old key
        self.assertEqual(server.load_config()['api_key'], 'sk-deepseek-1234567890')
        self.assertNotIn('api_keys', out)
        self.assertNotIn('sk-openai', json.dumps(out))
        # keys can't be planted through the settings fields
        save({'api_keys': {'api.deepseek.com': 'evil'}})
        self.assertEqual(server.load_config()['api_key'], 'sk-deepseek-1234567890')
        # the settings file keeps keys only in the per-host map
        stored = json.loads(server.CONFIG.read_text('utf-8'))
        self.assertNotIn('api_key', stored)
        self.assertEqual(stored['api_keys']['api.openai.com'], 'sk-openai-0987654321')
        save({'clear_api_key': True})
        self.assertEqual(server.load_config()['api_key'], '')
        self.assertEqual(server.load_config()['api_keys'].get('api.openai.com'), 'sk-openai-0987654321')

    def test_old_settings_keep_their_key_for_the_saved_address(self):
        saved = server.CONFIG.read_text('utf-8') if server.CONFIG.exists() else None
        try:
            server.CONFIG.write_text(json.dumps({'provider': 'deepseek', 'base_url': 'https://api.deepseek.com',
                                                 'api_key': 'sk-legacy', 'tts_api_key': 'tts-legacy',
                                                 'tts_base_url': 'https://api.elevenlabs.io', 'tts_provider': 'elevenlabs',
                                                 'tts_default': 2}), 'utf-8')
            cfg = server.load_config()
            self.assertEqual(cfg['api_key'], 'sk-legacy')
            self.assertEqual(cfg['api_keys'], {'api.deepseek.com': 'sk-legacy'})
            self.assertEqual(cfg['tts_api_key'], 'tts-legacy')
        finally:
            server.CONFIG.write_text(saved, 'utf-8') if saved else server.CONFIG.unlink()

    def test_voice_key_follows_voice_service(self):
        save = lambda d: server.api_post('/api/settings', d)
        save({'tts_provider': 'elevenlabs', 'tts_base_url': 'https://api.elevenlabs.io', 'tts_api_key': 'xi-123'})
        save({'tts_provider': 'openai', 'tts_base_url': 'https://api.openai.com/v1'})
        self.assertNotEqual(server.load_config()['tts_api_key'], 'xi-123')
        save({'tts_provider': 'elevenlabs', 'tts_base_url': 'https://api.elevenlabs.io'})
        self.assertEqual(server.load_config()['tts_api_key'], 'xi-123')

    # ---------------------------------------------------------------- one debrief at a time

    def test_debrief_runs_once_and_blocks_new_lines(self):
        cid = self.new_conversation()
        with server.connect() as db:
            db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', 'Hi there.', ?)",
                       (cid, server.now()))
        real = llm.complete_json
        started, release, calls = threading.Event(), threading.Event(), []

        def slow(cfg, msgs, **kw):
            if kw.get('task') == 'debrief':
                calls.append(1)
                started.set()
                release.wait(5)
            return real(cfg, msgs, **kw)
        llm.complete_json = slow
        user = self.user
        results = {}

        def first():
            server.set_user(user)
            results['first'] = server.api_post(f'/api/conversations/{cid}/finish', {})
        t = threading.Thread(target=first)
        try:
            t.start()
            self.assertTrue(started.wait(5))
            with self.assertRaises(server.ApiError) as again:
                server.api_post(f'/api/conversations/{cid}/finish', {})
            self.assertEqual(again.exception.status, 409)
            with self.assertRaises(server.ApiError) as say:
                server.stream_reply(FakeHandler(), cid, 'One more thing.')
            self.assertEqual(say.exception.status, 409)
            release.set()
            t.join(10)
            # once it is done, asking again returns the saved debrief without another model call
            out = server.api_post(f'/api/conversations/{cid}/finish', {})
        finally:
            release.set()
            llm.complete_json = real
        self.assertEqual(len(calls), 1)
        self.assertEqual(results['first']['status'], 'done')
        self.assertEqual(out['debrief'], results['first']['debrief'])

    # ---------------------------------------------------------------- calendar and usage page

    def test_calendar_month_lists_each_days_practice(self):
        cid = self.new_conversation()
        day = server.today().isoformat()
        with server.connect() as db:
            for text in ('Hello.', 'Could we talk?'):
                db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                           (cid, text, day + 'T10:00:00'))
            db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', 'Old.', '2001-02-03T09:00:00')",
                       (cid,))
        cal = server.api_get('/api/calendar', 'month=' + day[:7])
        self.assertEqual(cal['month'], day[:7])
        today_info = cal['days'][day]
        self.assertGreaterEqual(today_info['sentences'], 2)
        self.assertIn(cid, [c['id'] for c in today_info['conversations']])
        self.assertGreaterEqual(cal['summary']['practice_days'], 1)
        self.assertEqual(cal['first_month'], '2001-02')
        old = server.api_get('/api/calendar', 'month=2001-02')
        self.assertEqual(old['days']['2001-02-03']['sentences'], 1)
        self.assertEqual(old['days']['2001-02-03']['conversations'], [])  # the conversation belongs to its own day
        self.assertEqual(server.api_get('/api/calendar', 'month=nonsense')['month'], day[:7])
        dec = server.api_get('/api/calendar', 'month=2030-12')
        self.assertEqual(dec['days'], {})

    def test_usage_summary_names_the_costliest_conversations(self):
        cid = self.new_conversation()
        server.record_usage({'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'roleplay',
                             'prompt_tokens': 1000, 'completion_tokens': 200}, cid)
        top = server.api_get('/api/usage/summary', 'days=7')['top_conversations']
        mine = next(c for c in top if c['conversation_id'] == cid)
        self.assertGreaterEqual(mine['total_tokens'], 1200)
        self.assertTrue(mine.get('title'))

    # ---------------------------------------------------------------- development mode

    def test_dev_mode_injects_reload_script_and_reports_changes(self):
        import shutil, http.client
        folder = Path(tempfile.mkdtemp())
        for name in ('index.html', 'app.js', 'app.css'):
            shutil.copy(server.STATIC / name, folder / name)
        old_static, old_dev = server.STATIC, server.DEV
        server.STATIC, server.DEV = folder, True
        try:
            status, headers, body = self.get('/')
            self.assertIn(b'/__dev/events', body)
            self.assertTrue(headers['ETag'].startswith('"dev-'))
            conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
            conn.request('GET', '/__dev/events')
            resp = conn.getresponse()

            def next_event():
                line = b''
                while not line.startswith(b'data:'):
                    line = resp.fp.readline()
                return json.loads(line[5:])['assets']
            first = next_event()
            (folder / 'app.css').write_text((folder / 'app.css').read_text('utf-8') + '\n.x{color:red}', 'utf-8')
            second = next_event()
            self.assertNotEqual(first['app.css'], second['app.css'])
            self.assertEqual(first['app.js'], second['app.js'])
            conn.close()
        finally:
            server.STATIC, server.DEV = old_static, old_dev
        status, _, body = self.get('/')
        self.assertNotIn(b'/__dev/events', body)
        self.assertEqual(self.get('/__dev/events')[0], 404)  # does not exist outside development mode

    def test_dev_watcher_names_changed_files(self):
        import dev
        a = {Path('server.py'): 1, Path('llm.py'): 1}
        self.assertEqual(dev.changed(a, {Path('server.py'): 2, Path('llm.py'): 1}), ['server.py'])
        self.assertEqual(dev.changed(a, {Path('server.py'): 1}), ['llm.py'])
        self.assertEqual(dev.changed(a, dict(a)), [])


if __name__ == '__main__':
    unittest.main()
