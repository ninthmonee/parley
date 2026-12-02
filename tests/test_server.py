import json, os, sys, tempfile, threading, unittest, urllib.request
import time
from pathlib import Path
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp()
os.environ['PARLEY_DB'] = os.path.join(TMP, 'test.sqlite3')
import server, prompts, llm  # noqa: E402


PATHS = ('DB', 'DATA', 'CONFIG', 'ACCOUNTS', 'USERS')


def use_data_dir(folder):
    """Point the server at a fresh data folder; returns the previous paths for restore_data_dir()."""
    old = {k: getattr(server, k) for k in PATHS}
    folder = Path(folder)
    server.DB, server.DATA, server.CONFIG = folder / 'parley.sqlite3', folder, folder / 'config.json'
    server.ACCOUNTS, server.USERS = folder / 'accounts.sqlite3', folder / 'users'
    return old


def restore_data_dir(old):
    for k, v in old.items():
        setattr(server, k, v)


class ParleyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = use_data_dir(tempfile.mkdtemp())
        cls.user = server.create_user('tester', 'secret123')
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

    def post(self, path, body):
        req = urllib.request.Request(f'http://127.0.0.1:{self.port}{path}', json.dumps(body).encode(),
                                     {'Content-Type': 'application/json', 'Cookie': f'{server.SESSION_COOKIE}={self.token}'})
        with urllib.request.urlopen(req) as r:
            return r.read().decode()

    def test_full_flow(self):
        server.api_post('/api/today/generate', {})
        today = server.api_get('/api/today', '')
        self.assertGreaterEqual(len(today['scenarios']), 6)
        cid = server.api_post('/api/conversations', {'scenario_id': today['scenarios'][0]['id']})['id']
        raw = self.post(f'/api/conversations/{cid}/say', {'text': "I am agree, but the testing don't finish yet."})
        events = [json.loads(l[5:]) for l in raw.split('\n\n') if l.startswith('data:')]
        self.assertEqual(events[0]['type'], 'user')
        self.assertEqual(events[-1]['type'], 'done')
        fb = server.api_post(f'/api/messages/{events[0]["id"]}/check', {})
        self.assertFalse(fb['ok'])
        hint = server.api_post(f'/api/conversations/{cid}/hint', {'draft': '我担心测试不够'})
        self.assertTrue(hint['options'])
        conv = server.api_post(f'/api/conversations/{cid}/finish', {})
        self.assertEqual(conv['status'], 'done')
        self.assertTrue(conv['debrief']['corrections'])
        self.assertGreater(conv['usage']['calls'], 0)
        self.assertGreater(conv['usage']['total_tokens'], 0)
        self.assertGreater(conv['usage']['priced_calls'], 0)
        mistakes = [i for i in conv['items'] if i['kind'] == 'mistake']
        self.assertTrue(mistakes)
        # New items are due tomorrow, not today.
        self.assertEqual(server.api_get('/api/review', '')['total'], 0)
        r = server.api_post('/api/review/rate', {'id': mistakes[0]['id'], 'result': 'good'})
        self.assertEqual(r['stage'], 1)
        expr = [i for i in conv['items'] if i['kind'] == 'expression'][0]
        self.assertTrue(server.api_post(f'/api/items/{expr["id"]}', {'saved': True})['saved'])
        st = server.api_get('/api/stats', '')
        self.assertGreaterEqual(len(st['sessions']), 1)
        self.assertEqual(st['streak'], 1)
        usage = server.api_get('/api/usage/summary', 'days=30')
        self.assertGreater(usage['totals']['calls'], 0)
        self.assertGreater(usage['totals']['total_tokens'], 0)
        self.assertTrue(any(m['provider'] == 'demo' for m in usage['by_model']))
        history = server.api_get('/api/history', '')['conversations']
        self.assertGreater(next(c for c in history if c['id'] == cid)['tokens'], 0)
        retry = server.api_post(f'/api/conversations/{cid}/retry', {})
        self.assertNotEqual(retry['id'], cid)

    def test_pricing_unknown_and_override(self):
        self.assertFalse(server.pricing.resolve({}, 'custom', 'mystery-model')['priced'])
        amount, price = server.pricing.cost({'price_input': 1, 'price_output': 2}, 'custom', 'mystery-model', 1_000_000, 500_000)
        self.assertTrue(price['priced'])
        self.assertAlmostEqual(amount, 2.0)

    def test_finish_requires_a_line(self):
        server.api_post('/api/today/generate', {})
        sid = server.api_get('/api/today', '')['scenarios'][0]['id']
        cid = server.api_post('/api/conversations', {'scenario_id': sid})['id']
        with self.assertRaises(server.ApiError):
            server.api_post(f'/api/conversations/{cid}/finish', {})

    def test_deepseek_voice_is_default(self):
        cfg = server.load_config()
        self.assertEqual(cfg['tts_provider'], 'deepseek')
        self.assertFalse(server.tts_ready({**cfg, 'provider': 'demo', 'base_url': '', 'api_key': ''}))
        self.assertTrue(server.tts_ready({**cfg, 'base_url': 'https://api.deepseek.com', 'api_key': 'sk-x'}))
        # Old settings files that still use the browser voice are moved to DeepSeek once.
        saved = server.CONFIG.read_text('utf-8') if server.CONFIG.exists() else None
        server.CONFIG.write_text(json.dumps({'tts_provider': 'browser'}), 'utf-8')
        self.assertEqual(server.load_config()['tts_provider'], 'deepseek')
        server.CONFIG.write_text(json.dumps({'tts_provider': 'browser', 'tts_default': 2}), 'utf-8')
        self.assertEqual(server.load_config()['tts_provider'], 'browser')
        server.CONFIG.write_text(saved, 'utf-8') if saved else server.CONFIG.unlink()

    def test_settings_hide_key(self):
        out = server.api_post('/api/settings', {'provider': 'deepseek', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-flash', 'api_key': 'sk-1234567890abcdef'})
        self.assertNotIn('api_key', out)
        self.assertTrue(out['api_key_set'])
        with self.assertRaises(server.ApiError):
            server.api_post('/api/settings', {'extra': '[1]'})
        server.api_post('/api/settings', {'provider': 'demo', 'clear_api_key': True})

    def test_schedule(self):
        self.assertEqual(server.schedule(0, 'good')[0], 1)
        self.assertEqual(server.schedule(3, 'hard')[0], 2)
        self.assertEqual(server.schedule(4, 'again')[0], 0)

    def test_debrief_keeps_user_marked_items(self):
        server.api_post('/api/today/generate', {})
        sid = server.api_get('/api/today', '')['scenarios'][0]['id']
        cid = server.api_post('/api/conversations', {'scenario_id': sid})['id']
        with server.connect() as db:
            cur = db.execute('''INSERT INTO items(kind, conversation_id, data, saved, due, created_at, origin)
                                VALUES ('expression',?,?,1,?,?, 'user')''',
                             (cid, json.dumps({'en': 'keep this', 'zh': '保留这条'}),
                              (server.today() + __import__('datetime').timedelta(days=1)).isoformat(), server.now()))
            item_id = cur.lastrowid
            db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                       (cid, "I am agree with the plan.", server.now()))
        server.api_post(f'/api/conversations/{cid}/finish', {})
        with server.connect() as db:
            self.assertIsNotNone(db.execute('SELECT id FROM items WHERE id=?', (item_id,)).fetchone())

    def test_async_generation_job_reports_progress(self):
        job = server.api_post('/api/today/generate/async', {})
        self.assertIn('id', job)
        for _ in range(80):
            current = server.find_generation_job(job['id'])
            if current and current['status'] in ('done', 'error'):
                break
            time.sleep(.05)
        self.assertEqual(current['status'], 'done')
        self.assertEqual(current['progress'], 100)

    def test_theme_generation_validates_tokens(self):
        theme = server.api_post('/api/theme/generate', {'prompt': '暖色纸张'})['theme']
        self.assertTrue(theme['tokens']['paper'].startswith('#'))
        self.assertGreaterEqual(server._contrast(theme['tokens']['ink'], theme['tokens']['paper']), 4.5)
        self.assertIn('doubao', server.tts.PRESETS)

    def test_json_extraction_and_cleaning(self):
        self.assertEqual(llm.extract_json('```json\n{"a": 1}\n```'), {'a': 1})
        self.assertEqual(llm.extract_json('<think>x</think> sure: {"a": 2} done'), {'a': 2})
        d = prompts.clean_debrief({'scores': {'task': 140, 'grammar': 'x'}, 'corrections': [{'original': 'a', 'corrected': 'b', 'type': 'nope'}]})
        self.assertEqual(d['scores']['task'], 100)
        self.assertEqual(d['scores']['grammar'], 0)
        self.assertEqual(d['corrections'][0]['type'], 'other')
        self.assertIsNone(prompts.clean_scenario({'title': 'x'}))

    def test_rejects_foreign_host(self):
        req = urllib.request.Request(f'http://127.0.0.1:{self.port}/api/today', headers={'Host': 'evil.example'})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)


class GrammarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()

    def test_lesson_drill_check_finish(self):
        import grammar
        self.assertEqual(len(grammar.TOPIC), 37)
        lesson = server.api_post('/api/grammar/present_perfect/lesson', {})
        self.assertTrue(lesson['rules'])
        self.assertTrue(server.api_get('/api/grammar/present_perfect', '')['lesson'])
        sess = server.api_post('/api/grammar/drill', {'topic': 'present_perfect'})
        self.assertEqual(len(sess['items']), 8)
        first = sess['items'][0]
        ok = server.api_post(f'/api/grammar/sessions/{sess["id"]}/check', {'index': 0, 'answer': first['answers'][0]})
        self.assertEqual(ok['verdict'], 'correct')
        before = len(server.api_get('/api/items', '')['items'])
        bad = server.api_post(f'/api/grammar/sessions/{sess["id"]}/check', {'index': 5, 'answer': 'I finish slides yesterday'})
        self.assertNotEqual(bad['verdict'], 'correct')
        after = server.api_get('/api/items', '')['items']
        self.assertEqual(len(after), before + 1)
        self.assertEqual(after[0]['data']['source'], 'grammar')
        skipped = server.api_post(f'/api/grammar/sessions/{sess["id"]}/check', {'index': 6, 'skip': True})
        self.assertTrue(skipped['skipped'])
        self.assertEqual(server.api_get('/api/items', '')['items'][0]['data']['original'], '')
        done = server.api_post(f'/api/grammar/sessions/{sess["id"]}/finish', {})
        self.assertEqual(done['score'], round(1 / 8 * 100))
        overview = server.api_get('/api/grammar', '')
        pp = next(t for t in overview['topics'] if t['key'] == 'present_perfect')
        self.assertEqual(pp['status'], 'learning')
        self.assertIn('present_perfect', overview['studying'])
        mix = server.api_post('/api/grammar/drill', {'topic': 'mix'})
        self.assertIn('present_perfect', mix['topics'])
        with self.assertRaises(server.ApiError):
            server.api_post('/api/grammar/drill', {'topic': 'nope'})

    def test_quick_verdict(self):
        import grammar
        item = {'answers': ["haven't read"]}
        self.assertEqual(grammar.quick_verdict(item, "Haven’t read."), 'correct')
        self.assertIsNone(grammar.quick_verdict(item, 'didnt read'))


class FunFeaturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()

    def finish_with_line(self, cid, line="I am agree, but the testing don't finish yet."):
        with server.connect() as db:
            db.execute("INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)", (cid, line, server.now()))
        return server.api_post(f'/api/conversations/{cid}/finish', {})

    def test_series_memory_flows_into_next_episode(self):
        ser = server.api_post('/api/series', {'premise_key': 'new_job'})
        self.assertEqual(len(ser['episodes']), 8)
        self.assertEqual(ser['next'], 1)
        first = server.api_post(f'/api/series/{ser["id"]}/next', {})
        again = server.api_post(f'/api/series/{ser["id"]}/next', {})
        self.assertEqual(first, again)  # same unfinished episode is reused
        cid = server.api_post('/api/conversations', {'scenario_id': first['scenario_id']})['id']
        self.assertEqual(server.api_post('/api/conversations', {'scenario_id': first['scenario_id']})['id'], cid)
        conv = self.finish_with_line(cid)
        self.assertTrue(conv['debrief']['recap_en'])
        ser = server.api_get(f'/api/series/{ser["id"]}', '')
        self.assertEqual(ser['done'], 1)
        self.assertEqual(ser['next'], 2)
        second = server.api_post(f'/api/series/{ser["id"]}/next', {})
        with server.connect() as db:
            sc = server.get_scenario(db, second['scenario_id'])
        self.assertEqual(sc['memory'], [conv['debrief']['recap_en']])
        self.assertEqual(sc['partner']['name'], ser['episodes'][1]['partner'])
        self.assertEqual(sc['episode']['no'], 2)
        # Series episodes do not appear among today's daily scenarios.
        self.assertNotIn(second['scenario_id'], [s['id'] for s in server.api_get('/api/today', '')['scenarios']])
        self.assertEqual(server.api_get('/api/today', '')['series']['next']['no'], 2)

    def test_retry_compares_with_previous_and_raises_difficulty(self):
        server.api_post('/api/today/generate', {})
        sc = server.api_get('/api/today', '')['scenarios'][0]
        cid = server.api_post('/api/conversations', {'scenario_id': sc['id']})['id']
        first = self.finish_with_line(cid)
        self.assertNotIn('previous', first['debrief'])
        rid = server.api_post(f'/api/conversations/{cid}/retry', {'difficulty': 3})['id']
        with server.connect() as db:
            self.assertEqual(server.get_conversation(db, rid)['difficulty'], 3)
        second = self.finish_with_line(rid, "I see why they want that, but I have a concern.")
        self.assertEqual(second['debrief']['previous']['conversation_id'], cid)
        self.assertTrue(second['debrief']['progress']['fixed'])
        msgs = __import__('prompts').roleplay_messages(second['scenario'], 'B1', [], difficulty=3, listening=True)
        self.assertIn('Be tough', msgs[0]['content'])
        self.assertIn('LISTENING CHALLENGE', msgs[0]['content'])

    def test_challenges_unlock_by_progress(self):
        chs = server.api_get('/api/challenges', '')
        locked = [c for c in chs['challenges'] if not c['unlocked']]
        self.assertTrue(locked)
        with self.assertRaises(server.ApiError):
            server.api_post(f'/api/challenges/{locked[-1]["key"]}/start', {})
        if chs['good'] >= 1:
            r = server.api_post('/api/challenges/refund/start', {})
            with server.connect() as db:
                conv = server.get_conversation(db, r['id'])
            self.assertEqual(conv['difficulty'], 3)
            self.assertEqual(conv['scenario']['challenge'], 'refund')

    def test_story_drill(self):
        sess = server.api_post('/api/grammar/drill', {'topic': 'present_perfect'})
        self.assertTrue(sess['story']['title_zh'])
        self.assertTrue(all(i['context_zh'] for i in sess['items']))


class HelpersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()

    def test_translate_lookup_and_undelete(self):
        server.api_post('/api/today/generate', {})
        sc = server.api_get('/api/today', '')['scenarios'][0]
        cid = server.api_post('/api/conversations', {'scenario_id': sc['id']})['id']
        with server.connect() as db:
            mid = db.execute("SELECT id FROM messages WHERE conversation_id=? AND role='partner'", (cid,)).fetchone()['id']
        first = server.api_post(f'/api/messages/{mid}/translate', {})
        self.assertTrue(first['zh'])
        self.assertEqual(server.api_post(f'/api/messages/{mid}/translate', {}), first)  # cached
        with server.connect() as db:
            conv = server.get_conversation(db, cid)
        self.assertEqual(conv['messages'][0]['translation'], first)
        look = server.api_post('/api/lookup', {'text': 'heads-up', 'context': 'So, quick heads-up: the client wants it.'})
        self.assertTrue(look['meaning_zh'])
        with server.connect() as db:
            db.execute("INSERT INTO items(kind, data, saved, due, created_at) VALUES ('expression', '{}', 1, '2000-01-01', '2000-01-01')")
            iid = db.execute('SELECT max(id) FROM items').fetchone()[0]
        self.assertEqual(server.api_post(f'/api/items/{iid}', {'deleted': True})['deleted'], 1)
        self.assertEqual(server.api_post(f'/api/items/{iid}', {'deleted': False})['deleted'], 0)
        server.api_post(f'/api/items/{iid}', {'deleted': True})  # leave the shared test database clean
        cfg = server.api_post('/api/settings', {'onboarded': True, 'brief_open': False})
        self.assertTrue(cfg['onboarded'])
        self.assertFalse(cfg['brief_open'])


class AuthTest(unittest.TestCase):
    """Accounts: register, sign in, keep each user's practice data and personal settings apart."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.old = use_data_dir(cls.dir)
        # Practice data from before accounts existed.
        server.init_db()
        server.api_post('/api/today/generate', {})
        server.save_config({**server.load_config(), 'provider': 'demo', 'profile': {'name': 'Old Me'}, 'level': 'B2'})
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        restore_data_dir(cls.old)

    def call(self, path, body=None, token=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Cookie'] = f'{server.SESSION_COOKIE}={token}'
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f'http://127.0.0.1:{self.port}{path}', data, headers)
        try:
            with urllib.request.urlopen(req) as r:
                cookie = r.headers.get('Set-Cookie') or ''
                return r.status, json.loads(r.read() or b'{}'), cookie
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}'), ''

    @staticmethod
    def token(cookie):
        return cookie.split(';')[0].split('=', 1)[1]

    def test_accounts_keep_data_apart(self):
        status, me, _ = self.call('/api/auth/me')
        self.assertEqual((status, me['user'], me['has_users']), (200, None, False))
        self.assertEqual(self.call('/api/today')[0], 401)

        # The first account adopts the existing practice data and personal settings.
        status, out, cookie = self.call('/api/auth/register', {'username': 'carlos', 'password': 'secret123'})
        self.assertEqual(status, 200)
        self.assertTrue(out['user']['migrated'])
        a = self.token(cookie)
        self.assertEqual(self.call('/api/auth/me', token=a)[1]['user']['username'], 'carlos')
        self.assertGreaterEqual(len(self.call('/api/today', token=a)[1]['scenarios']), 6)
        self.assertEqual(self.call('/api/settings', token=a)[1]['profile']['name'], 'Old Me')

        # A second account starts empty, with its own profile, but shares the model settings.
        self.assertEqual(self.call('/api/auth/register', {'username': 'Carlos', 'password': 'secret123'})[0], 400)
        self.assertEqual(self.call('/api/auth/register', {'username': 'mia', 'password': '123'})[0], 400)
        status, out, cookie = self.call('/api/auth/register', {'username': 'mia', 'password': 'secret456', 'display_name': 'Mia'})
        self.assertFalse(out['user']['migrated'])
        b = self.token(cookie)
        self.assertEqual(self.call('/api/history', token=b)[1]['conversations'], [])
        self.assertEqual(self.call('/api/items', token=b)[1]['items'], [])
        self.call('/api/settings', {'profile': {'name': 'Mia'}, 'level': 'A2', 'model': 'demo-2'}, token=b)
        self.assertEqual(self.call('/api/settings', token=a)[1]['profile']['name'], 'Old Me')
        self.assertEqual(self.call('/api/settings', token=a)[1]['level'], 'B2')
        self.assertEqual(self.call('/api/settings', token=a)[1]['model'], 'demo-2')  # shared

        # One user's conversation is not reachable by the other.
        sid = self.call('/api/today', token=a)[1]['scenarios'][0]['id']
        cid = self.call('/api/conversations', {'scenario_id': sid}, token=a)[1]['id']
        self.assertEqual(self.call(f'/api/conversations/{cid}', token=a)[0], 200)
        self.assertEqual(self.call(f'/api/conversations/{cid}', token=b)[0], 404)

        # Sign in, wrong password, sign out.
        self.assertEqual(self.call('/api/auth/login', {'username': 'mia', 'password': 'nope'})[0], 401)
        status, out, cookie = self.call('/api/auth/login', {'username': 'MIA', 'password': 'secret456'})
        self.assertEqual(out['user']['display_name'], 'Mia')
        c = self.token(cookie)
        self.call('/api/auth/logout', {}, token=c)
        self.assertEqual(self.call('/api/today', token=c)[0], 401)
        self.assertEqual(self.call('/api/today', token=b)[0], 200)


if __name__ == '__main__':
    unittest.main()
