"""Regression tests: user context, streaming, backups, sessions, static files and dev mode."""

import contextvars
import json
import os
import queue
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from parley.core import config as core_config
from parley.core.config import configure_runtime
from parley.core.context import current_user, db_path, set_user, user_dir
from parley.core.errors import ApiError
from parley.core.settings import load_config
from parley.db.connection import accounts, today
from parley.providers import llm
from parley.services import auth, conversations, scenarios, usage
from parley.web import static as web_static

import helpers
from helpers import DEFAULT_STATIC, ApiTestCase, client_for


def usage_rows(path):
    if not Path(path).exists():
        return 0
    db = sqlite3.connect(path)
    try:
        return db.execute('SELECT COUNT(*) FROM usage_events').fetchone()[0]
    finally:
        db.close()


class RobustnessTest(ApiTestCase):
    # ---------------------------------------------------------------- user context

    def test_user_is_visible_in_copied_context_threads(self):
        """Parallel scenario generation runs in a thread pool; usage must land in the user's own database."""
        self.activate()
        with ThreadPoolExecutor(max_workers=1) as pool:
            seen = pool.submit(contextvars.copy_context().run, current_user).result()
        self.assertEqual(seen and seen['id'], self.user['id'])

    def test_parallel_generation_usage_goes_to_user_db(self):
        real = llm.complete_json
        calls = []

        def fake(cfg, msgs, **kw):
            calls.append(kw.get('task'))
            llm._report(cfg, kw.get('task'), 'm',
                        usage={'prompt_tokens': 10, 'completion_tokens': 5})
            return {'scenarios': []}

        self.activate()
        before_user, before_legacy = usage_rows(db_path()), usage_rows(core_config.DB)
        try:
            with mock.patch.object(llm, 'complete_json', fake):
                with llm.capture_usage(lambda event: usage.record_usage(event, None)):
                    with self.assertRaises(ApiError):
                        scenarios.generate_scenarios(load_config())
        finally:
            llm.complete_json = real
        self.assertEqual(len(calls), 3)  # two parallel batches, then the single-call fallback
        self.assertEqual(usage_rows(db_path()) - before_user, 3)
        self.assertEqual(usage_rows(core_config.DB), before_legacy)

    # ---------------------------------------------------------------- streaming

    def test_visible_reply_never_shows_part_of_the_end_marker(self):
        self.assertEqual(conversations.visible_reply('Bye then. [['), 'Bye then. ')
        self.assertEqual(conversations.visible_reply('Bye then. [[EN'), 'Bye then. ')
        self.assertEqual(conversations.visible_reply('Bye then. [[END]]'), 'Bye then. ')
        self.assertEqual(conversations.visible_reply('a [b'), 'a [b')
        self.assertEqual(conversations.visible_reply('Bye [[', final=True), 'Bye [[')

    def test_stream_sends_deltas_that_add_up_to_the_reply(self):
        real = llm.stream

        def fake(cfg, msgs, **kw):
            yield from ['Fine, ', "let's wrap ", 'up. [', '[EN', 'D]]']

        try:
            with mock.patch.object(llm, 'stream', fake):
                cid = self.new_conversation()
                events = self.say(cid, 'Thanks, see you.')
        finally:
            llm.stream = real
        self.assertEqual(events[0]['type'], 'user')
        done = events[-1]
        self.assertEqual(done['type'], 'done')
        self.assertTrue(done['ended'])
        joined = ''.join(e['delta'] for e in events if e['type'] == 'delta')
        self.assertNotIn('[', joined)
        self.assertEqual(joined.strip(), done['text'])
        self.assertEqual(done['text'], "Fine, let's wrap up.")

    def test_client_leaving_mid_stream_is_handled_quietly(self):
        real = llm.stream
        closed = []

        def fake(cfg, msgs, **kw):
            try:
                for word in ['one ', 'two ', 'three ', 'four ']:
                    yield word
            finally:
                closed.append(True)

        try:
            with mock.patch.object(llm, 'stream', fake):
                cid = self.new_conversation()
                before = self.message_count(cid)
                self.activate()
                stream = conversations.prepare_stream(cid, 'Hello?')
                self.assertEqual(next(stream)['type'], 'user')
                self.assertEqual(next(stream)['type'], 'delta')
                stream.close()  # the browser leaves after the first delta
        finally:
            llm.stream = real
        self.assertEqual(closed, [True])  # provider stream closed right away
        self.assertEqual(self.message_count(cid), before)  # half-finished turn removed

    def test_completed_stream_keeps_the_saved_reply(self):
        cid = self.new_conversation()
        before = self.message_count(cid)
        events = self.say(cid, 'Is it ok?')
        self.assertEqual(events[-1]['type'], 'done')
        self.assertEqual(self.message_count(cid), before + 2)

    def test_stopped_stream_still_records_usage(self):
        events = []

        class Resp:
            headers = {'Content-Type': 'text/event-stream'}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                for word in ['Hi', ' there', ' friend']:
                    yield ('data: ' + json.dumps(
                        {'choices': [{'delta': {'content': word}}]}
                    ) + '\n').encode()

        real = llm._request
        llm._request = lambda cfg, body, timeout: Resp()
        try:
            cfg = {'provider': 'openai', 'base_url': 'https://example.invalid/v1',
                   'api_key': 'k', 'model': 'm'}
            with llm.capture_usage(events.append):
                stream = llm.stream(cfg, [{'role': 'user', 'content': 'hello'}], task='roleplay')
                next(stream)
                stream.close()
        finally:
            llm._request = real
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]['estimated'])

    # ---------------------------------------------------------------- backup and sessions

    def test_concurrent_backups_are_complete_and_leave_no_files(self):
        def backup(_):
            client = client_for(self.token)
            try:
                response = client.get('/api/backup')
                return response.status_code, response.content
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(backup, range(4)))
        for status, body in results:
            self.assertEqual(status, 200)
            self.assertTrue(body.startswith(b'SQLite format 3'))
        folder = user_dir(self.user)
        self.assertEqual(list(folder.glob('.backup*')), [])

    def test_expired_sessions_are_pruned(self):
        with accounts() as db:
            db.execute(
                "INSERT INTO sessions(token, user_id, created_at) "
                "VALUES ('old-token', ?, '2000-01-01T00:00:00')",
                (self.user['id'],),
            )
        self.assertGreaterEqual(auth.prune_sessions(), 1)
        with accounts() as db:
            self.assertIsNone(
                db.execute("SELECT 1 FROM sessions WHERE token='old-token'").fetchone()
            )
            self.assertIsNotNone(
                db.execute('SELECT 1 FROM sessions WHERE token=?', (self.token,)).fetchone()
            )

    # ---------------------------------------------------------------- static files

    @unittest.skipUnless((DEFAULT_STATIC / 'app.css').is_file(), 'run ./parley build first')
    def test_static_files_use_etag_and_gzip(self):
        response = self.get('/app.css', headers={'Accept-Encoding': 'gzip'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get('content-encoding'), 'gzip')
        # httpx decompresses the body while keeping the encoding header.
        self.assertEqual(response.content, (DEFAULT_STATIC / 'app.css').read_bytes())
        cached = self.get('/app.css', headers={'If-None-Match': response.headers['etag']})
        self.assertEqual(cached.status_code, 304)
        self.assertEqual(cached.content, b'')

    @unittest.skipUnless((DEFAULT_STATIC / 'app.css').is_file(), 'run ./parley build first')
    def test_fonts_are_served_and_cached_for_good(self):
        fonts = sorted((DEFAULT_STATIC / 'fonts').glob('*.woff'))
        self.assertTrue(fonts)
        for font in fonts:
            self.assertIn(f'fonts/{font.name}', (DEFAULT_STATIC / 'app.css').read_text('utf-8'))
        response = self.get('/fonts/' + fonts[0].name)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-type'], 'font/woff')
        self.assertIn('immutable', response.headers['cache-control'])
        self.assertEqual(response.content, fonts[0].read_bytes())
        self.assertEqual(self.get('/fonts/missing.woff').status_code, 404)
        self.assertEqual(self.get('/fonts/..%2fapp.js').status_code, 404)

    # ---------------------------------------------------------------- API keys per service

    def test_switching_provider_never_reuses_another_companys_key(self):
        save = lambda data: self.post('/api/settings', data).json()
        save({'provider': 'deepseek', 'base_url': 'https://api.deepseek.com',
              'model': 'deepseek-chat', 'api_key': 'sk-deepseek-1234567890'})
        out = save({'provider': 'openai', 'base_url': 'https://api.openai.com/v1',
                    'model': 'gpt-4o-mini'})
        self.assertFalse(out['api_key_set'])
        self.assertEqual(load_config()['api_key'], '')
        save({'api_key': 'sk-openai-0987654321'})
        self.assertEqual(load_config()['api_key'], 'sk-openai-0987654321')
        out = save({'provider': 'deepseek', 'base_url': 'https://api.deepseek.com',
                    'model': 'deepseek-chat'})
        self.assertTrue(out['api_key_set'])  # switching back finds the old key
        self.assertEqual(load_config()['api_key'], 'sk-deepseek-1234567890')
        self.assertNotIn('api_keys', out)
        self.assertNotIn('sk-openai', json.dumps(out))
        # keys can't be planted through the settings fields
        save({'api_keys': {'api.deepseek.com': 'evil'}})
        self.assertEqual(load_config()['api_key'], 'sk-deepseek-1234567890')
        # the settings file keeps keys only in the per-host map
        stored = json.loads(core_config.CONFIG.read_text('utf-8'))
        self.assertNotIn('api_key', stored)
        self.assertEqual(stored['api_keys']['api.openai.com'], 'sk-openai-0987654321')
        save({'clear_api_key': True})
        self.assertEqual(load_config()['api_key'], '')
        self.assertEqual(
            load_config()['api_keys'].get('api.openai.com'), 'sk-openai-0987654321'
        )

    def test_old_settings_keep_their_key_for_the_saved_address(self):
        saved = core_config.CONFIG.read_text('utf-8') if core_config.CONFIG.exists() else None
        try:
            core_config.CONFIG.write_text(json.dumps({
                'provider': 'deepseek', 'base_url': 'https://api.deepseek.com',
                'api_key': 'sk-legacy', 'tts_api_key': 'tts-legacy',
                'tts_base_url': 'https://api.elevenlabs.io', 'tts_provider': 'elevenlabs',
                'tts_default': 2,
            }), 'utf-8')
            cfg = load_config()
            self.assertEqual(cfg['api_key'], 'sk-legacy')
            self.assertEqual(cfg['api_keys'], {'api.deepseek.com': 'sk-legacy'})
            self.assertEqual(cfg['tts_api_key'], 'tts-legacy')
        finally:
            if saved:
                core_config.CONFIG.write_text(saved, 'utf-8')
            else:
                core_config.CONFIG.unlink(missing_ok=True)

    def test_voice_key_follows_voice_service(self):
        save = lambda data: self.post('/api/settings', data).json()
        save({'tts_provider': 'elevenlabs', 'tts_base_url': 'https://api.elevenlabs.io',
              'tts_api_key': 'xi-123'})
        save({'tts_provider': 'openai', 'tts_base_url': 'https://api.openai.com/v1'})
        self.assertNotEqual(load_config()['tts_api_key'], 'xi-123')
        save({'tts_provider': 'elevenlabs', 'tts_base_url': 'https://api.elevenlabs.io'})
        self.assertEqual(load_config()['tts_api_key'], 'xi-123')

    # ---------------------------------------------------------------- one debrief at a time

    def test_debrief_runs_once_and_blocks_new_lines(self):
        cid = self.new_conversation()
        self.add_user_message(cid, 'Hi there.')
        real = llm.complete_json
        started, release, calls = threading.Event(), threading.Event(), []

        def slow(cfg, msgs, **kw):
            if kw.get('task') == 'debrief':
                calls.append(1)
                started.set()
                release.wait(5)
            return real(cfg, msgs, **kw)

        user = self.user
        results = {}

        def first():
            set_user(user)
            results['first'] = conversations.request_finish(load_config(), cid)

        thread = threading.Thread(target=first)
        try:
            with mock.patch.object(llm, 'complete_json', slow):
                thread.start()
                self.assertTrue(started.wait(5))
                self.activate()
                with self.assertRaises(ApiError) as again:
                    conversations.request_finish(load_config(), cid)
                self.assertEqual(again.exception.status, 409)
                with self.assertRaises(ApiError) as say:
                    conversations.prepare_stream(cid, 'One more thing.')
                self.assertEqual(say.exception.status, 409)
                release.set()
                thread.join(10)
                # once it is done, asking again returns the saved debrief without another model call
                out = conversations.request_finish(load_config(), cid)
        finally:
            release.set()
            llm.complete_json = real
        self.assertEqual(len(calls), 1)
        self.assertEqual(results['first']['status'], 'done')
        self.assertEqual(out['debrief'], results['first']['debrief'])

    # ---------------------------------------------------------------- calendar and usage

    def test_calendar_month_lists_each_days_practice(self):
        cid = self.new_conversation()
        day = today().isoformat()
        self.activate()
        with self.connect() as db:
            for text in ('Hello.', 'Could we talk?'):
                db.execute(
                    "INSERT INTO messages(conversation_id, role, content, created_at) "
                    "VALUES (?, 'user', ?, ?)",
                    (cid, text, day + 'T10:00:00'),
                )
            db.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at) "
                "VALUES (?, 'user', 'Old.', '2001-02-03T09:00:00')",
                (cid,),
            )
        cal = self.get('/api/calendar?month=' + day[:7]).json()
        self.assertEqual(cal['month'], day[:7])
        today_info = cal['days'][day]
        self.assertGreaterEqual(today_info['sentences'], 2)
        self.assertIn(cid, [c['id'] for c in today_info['conversations']])
        self.assertGreaterEqual(cal['summary']['practice_days'], 1)
        self.assertEqual(cal['first_month'], '2001-02')
        old = self.get('/api/calendar?month=2001-02').json()
        self.assertEqual(old['days']['2001-02-03']['sentences'], 1)
        self.assertEqual(old['days']['2001-02-03']['conversations'], [])
        self.assertEqual(self.get('/api/calendar?month=nonsense').json()['month'], day[:7])
        self.assertEqual(self.get('/api/calendar?month=2030-12').json()['days'], {})

    def test_usage_summary_names_the_costliest_conversations(self):
        cid = self.new_conversation()
        self.activate()
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'roleplay',
            'prompt_tokens': 1000, 'completion_tokens': 200,
        }, cid)
        top = self.get('/api/usage/summary?days=7').json()['top_conversations']
        mine = next(c for c in top if c['conversation_id'] == cid)
        self.assertGreaterEqual(mine['total_tokens'], 1200)
        self.assertTrue(mine.get('title'))

    # ---------------------------------------------------------------- development mode

    @unittest.skipUnless((DEFAULT_STATIC / 'app.css').is_file(), 'run ./parley build first')
    def test_dev_mode_injects_reload_script_and_reports_changes(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ('index.html', 'app.js', 'app.css'):
            shutil.copy(DEFAULT_STATIC / name, folder / name)
        configure_runtime(static=str(folder))
        self.addCleanup(configure_runtime, static=str(DEFAULT_STATIC))
        old = os.environ.get('PARLEY_DEV')
        os.environ['PARLEY_DEV'] = '1'

        def restore_env():
            if old is None:
                os.environ.pop('PARLEY_DEV', None)
            else:
                os.environ['PARLEY_DEV'] = old
        self.addCleanup(restore_env)

        response = self.get('/')
        self.assertIn(b'/__dev/events', response.content)
        self.assertTrue(response.headers['etag'].startswith('"dev-'))

        events = queue.Queue()

        def read_events(resp):
            try:
                for line in resp.iter_lines():
                    if line.startswith('data:'):
                        events.put(json.loads(line[5:])['assets'])
            except Exception:
                pass  # the response is closed after the assertions
            finally:
                events.put(None)

        with self.client.stream('GET', '/__dev/events') as resp:
            reader = threading.Thread(target=read_events, args=(resp,), daemon=True)
            reader.start()
            first = events.get(timeout=10)
            self.assertIsInstance(first, dict)
            (folder / 'app.css').write_text(
                (folder / 'app.css').read_text('utf-8') + '\n.x{color:red}', 'utf-8'
            )
            second = events.get(timeout=10)
            self.assertEqual(first['app.js'], second['app.js'])
            self.assertNotEqual(first['app.css'], second['app.css'])
            reader.join(5)

        restore_env()
        self.assertNotIn(b'/__dev/events', self.get('/').content)
        self.assertEqual(self.get('/__dev/events').status_code, 404)

    def test_dev_asset_versions_report_changed_files(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ('index.html', 'app.js', 'app.css'):
            shutil.copy(DEFAULT_STATIC / name, folder / name)
        configure_runtime(static=str(folder))
        self.addCleanup(configure_runtime, static=str(DEFAULT_STATIC))
        before = web_static.asset_versions()
        (folder / 'app.css').write_text(
            (folder / 'app.css').read_text('utf-8') + '\n.x{color:red}', 'utf-8'
        )
        after = web_static.asset_versions()
        self.assertNotEqual(before['app.css'], after['app.css'])
        self.assertEqual(before['app.js'], after['app.js'])
        # Rewriting a file with identical content is not a change worth reloading for.
        (folder / 'app.js').write_text((folder / 'app.js').read_text('utf-8'), 'utf-8')
        self.assertEqual(web_static.asset_versions()['app.js'], after['app.js'])
