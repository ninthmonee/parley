"""Business-flow regression tests for the FastAPI backend."""

import json
import shutil
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path

from parley.content import grammar, prompts
from parley.core import config as core_config
from parley.core.context import set_user
from parley.core.settings import load_config, save_config, tts_ready
from parley.db.connection import now, today
from parley.providers import llm, pricing, tts
from parley.services import catalog, review, themes

from helpers import ApiTestCase, client_for, cookie_token, parse_sse, reset_runtime


class ParleyTest(ApiTestCase):
    def test_http_sse_say_uses_the_signed_in_account(self):
        cid = self.new_conversation()
        response = self.post(
            f'/api/conversations/{cid}/say',
            {'text': 'Could we move the deadline to next week?'},
        )
        self.assertEqual(response.status_code, 200)
        events = parse_sse(response.text)
        self.assertEqual(events[0]['type'], 'user')
        self.assertEqual(events[-1]['type'], 'done')
        conversation = self.get(f'/api/conversations/{cid}').json()
        self.assertEqual(
            [message['role'] for message in conversation['messages']],
            ['partner', 'user', 'partner'],
        )

    def test_full_flow(self):
        self.post('/api/today/generate', {})
        today_page = self.get('/api/today').json()
        self.assertGreaterEqual(len(today_page['scenarios']), 6)
        cid = self.post(
            '/api/conversations', {'scenario_id': today_page['scenarios'][0]['id']}
        ).json()['id']
        events = self.say(cid, "I am agree, but the testing don't finish yet.")
        self.assertEqual(events[0]['type'], 'user')
        self.assertEqual(events[-1]['type'], 'done')
        fb = self.post(f'/api/messages/{events[0]["id"]}/check', {}).json()
        self.assertFalse(fb['ok'])
        hint = self.post(f'/api/conversations/{cid}/hint', {'draft': '我担心测试不够'}).json()
        self.assertTrue(hint['options'])
        conv = self.post(f'/api/conversations/{cid}/finish', {}).json()
        self.assertEqual(conv['status'], 'done')
        self.assertTrue(conv['debrief']['corrections'])
        self.assertEqual(
            conv['debrief']['score_meta']['rubric_version'], prompts.RUBRIC_VERSION
        )
        self.assertEqual(
            conv['debrief']['score_meta']['signals']['learner_turns'], 1
        )
        self.assertGreater(conv['usage']['calls'], 0)
        self.assertGreater(conv['usage']['total_tokens'], 0)
        self.assertGreater(conv['usage']['priced_calls'], 0)
        mistakes = [i for i in conv['items'] if i['kind'] == 'mistake']
        self.assertTrue(mistakes)
        # New items are due tomorrow, not today.
        self.assertEqual(self.get('/api/review').json()['total'], 0)
        rated = self.post('/api/review/rate', {'id': mistakes[0]['id'], 'result': 'good'}).json()
        self.assertEqual(rated['stage'], 1)
        expression = [i for i in conv['items'] if i['kind'] == 'expression'][0]
        self.assertTrue(self.post(f'/api/items/{expression["id"]}', {'saved': True}).json()['saved'])
        st = self.get('/api/stats').json()
        self.assertGreaterEqual(len(st['sessions']), 1)
        self.assertEqual(st['streak'], 1)
        usage = self.get('/api/usage/summary?days=30').json()
        self.assertGreater(usage['totals']['calls'], 0)
        self.assertGreater(usage['totals']['total_tokens'], 0)
        self.assertTrue(any(m['provider'] == 'demo' for m in usage['by_model']))
        history = self.get('/api/history').json()['conversations']
        self.assertGreater(next(c for c in history if c['id'] == cid)['tokens'], 0)
        retry = self.post(f'/api/conversations/{cid}/retry', {}).json()
        self.assertNotEqual(retry['id'], cid)

    def test_pricing_unknown_and_override(self):
        self.assertFalse(pricing.resolve({}, 'custom', 'mystery-model')['priced'])
        amount, price = pricing.cost(
            {'price_input': 1, 'price_output': 2}, 'custom', 'mystery-model',
            1_000_000, 500_000,
        )
        self.assertTrue(price['priced'])
        self.assertAlmostEqual(amount, 2.0)

    def test_finish_requires_a_line(self):
        cid = self.new_conversation()
        self.assertEqual(self.post(f'/api/conversations/{cid}/finish', {}).status_code, 400)

    def test_deepseek_voice_is_default(self):
        cfg = self.config()
        self.assertEqual(cfg['tts_provider'], 'deepseek')
        self.assertFalse(tts_ready({**cfg, 'provider': 'demo', 'base_url': '', 'api_key': ''}))
        self.assertTrue(tts_ready({
            **cfg, 'base_url': 'https://api.deepseek.com', 'api_key': 'sk-x',
        }))
        # Old settings files that still use the browser voice are moved to DeepSeek once.
        saved = core_config.CONFIG.read_text('utf-8') if core_config.CONFIG.exists() else None
        core_config.CONFIG.write_text(json.dumps({'tts_provider': 'browser'}), 'utf-8')
        self.assertEqual(load_config()['tts_provider'], 'deepseek')
        core_config.CONFIG.write_text(
            json.dumps({'tts_provider': 'browser', 'tts_default': 2}), 'utf-8'
        )
        self.assertEqual(load_config()['tts_provider'], 'browser')
        if saved:
            core_config.CONFIG.write_text(saved, 'utf-8')
        else:
            core_config.CONFIG.unlink(missing_ok=True)

    def test_settings_hide_key(self):
        out = self.post('/api/settings', {
            'provider': 'deepseek', 'base_url': 'https://api.deepseek.com',
            'model': 'deepseek-flash', 'api_key': 'sk-1234567890abcdef',
        }).json()
        self.assertNotIn('api_key', out)
        self.assertTrue(out['api_key_set'])
        self.assertEqual(self.post('/api/settings', {'extra': '[1]'}).status_code, 400)
        self.post('/api/settings', {'provider': 'demo', 'clear_api_key': True})

    def test_schedule(self):
        self.assertEqual(review.schedule(0, 'good')[0], 1)
        self.assertEqual(review.schedule(3, 'hard')[0], 2)
        self.assertEqual(review.schedule(4, 'again')[0], 0)

    def test_debrief_keeps_user_marked_items(self):
        cid = self.new_conversation()
        self.add_user_message(cid, 'I am agree with the plan.')
        self.activate()
        with self.connect() as db:
            cur = db.execute(
                '''INSERT INTO items(kind, conversation_id, data, saved, due, created_at, origin)
                   VALUES ('expression',?,?,1,?,?, 'user')''',
                (cid, json.dumps({'en': 'keep this', 'zh': '保留这条'}),
                 (today() + timedelta(days=1)).isoformat(), now()),
            )
            item_id = cur.lastrowid
        self.post(f'/api/conversations/{cid}/finish', {})
        self.activate()
        with self.connect() as db:
            self.assertIsNotNone(
                db.execute('SELECT id FROM items WHERE id=?', (item_id,)).fetchone()
            )

    def test_async_generation_job_reports_progress(self):
        job = self.post('/api/today/generate/async', {}).json()
        self.assertIn('id', job)
        current = job
        for _ in range(80):
            current = self.get(f'/api/jobs/{job["id"]}').json()
            if current['status'] in ('done', 'error'):
                break
            time.sleep(.05)
        self.assertEqual(current['status'], 'done')
        self.assertEqual(current['progress'], 100)

    def test_theme_generation_validates_tokens(self):
        theme = self.post('/api/theme/generate', {'prompt': '暖色纸张'}).json()['theme']
        self.assertTrue(theme['tokens']['paper'].startswith('#'))
        self.assertGreaterEqual(
            themes.contrast(theme['tokens']['ink'], theme['tokens']['paper']), 4.5
        )
        self.assertIn('doubao', tts.PRESETS)

    def test_json_extraction_and_cleaning(self):
        self.assertEqual(llm.extract_json('```json\n{"a": 1}\n```'), {'a': 1})
        self.assertEqual(llm.extract_json('<think>x</think> sure: {"a": 2} done'), {'a': 2})
        debrief = prompts.clean_debrief({
            'scores': {'task': 140, 'grammar': 'x'},
            'corrections': [{'original': 'a', 'corrected': 'b', 'type': 'nope'}],
        })
        self.assertEqual(debrief['scores']['task'], 100)
        self.assertEqual(debrief['scores']['grammar'], 0)
        self.assertEqual(debrief['corrections'][0]['type'], 'other')
        self.assertIsNone(prompts.clean_scenario({'title': 'x'}))

    def test_rejects_foreign_host(self):
        self.assertEqual(self.get('/api/today', headers={'Host': 'evil.example'}).status_code, 403)


class GrammarTest(ApiTestCase):
    def test_lesson_drill_check_finish(self):
        self.assertEqual(len(grammar.TOPIC), 37)
        lesson = self.post('/api/grammar/present_perfect/lesson', {}).json()
        self.assertTrue(lesson['rules'])
        self.assertTrue(self.get('/api/grammar/present_perfect').json()['lesson'])
        sess = self.post('/api/grammar/drill', {'topic': 'present_perfect'}).json()
        self.assertEqual(len(sess['items']), 8)
        first = sess['items'][0]
        ok = self.post(f'/api/grammar/sessions/{sess["id"]}/check',
                       {'index': 0, 'answer': first['answers'][0]}).json()
        self.assertEqual(ok['verdict'], 'correct')
        before = len(self.get('/api/items').json()['items'])
        bad = self.post(f'/api/grammar/sessions/{sess["id"]}/check',
                        {'index': 5, 'answer': 'I finish slides yesterday'}).json()
        self.assertNotEqual(bad['verdict'], 'correct')
        after = self.get('/api/items').json()['items']
        self.assertEqual(len(after), before + 1)
        self.assertEqual(after[0]['data']['source'], 'grammar')
        skipped = self.post(f'/api/grammar/sessions/{sess["id"]}/check',
                            {'index': 6, 'skip': True}).json()
        self.assertTrue(skipped['skipped'])
        self.assertEqual(self.get('/api/items').json()['items'][0]['data']['original'], '')
        done = self.post(f'/api/grammar/sessions/{sess["id"]}/finish', {}).json()
        self.assertEqual(done['score'], round(1 / 8 * 100))
        overview = self.get('/api/grammar').json()
        present_perfect = next(t for t in overview['topics'] if t['key'] == 'present_perfect')
        self.assertEqual(present_perfect['status'], 'learning')
        self.assertIn('present_perfect', overview['studying'])
        mix = self.post('/api/grammar/drill', {'topic': 'mix'}).json()
        self.assertIn('present_perfect', mix['topics'])
        self.assertEqual(self.post('/api/grammar/drill', {'topic': 'nope'}).status_code, 400)

    def test_quick_verdict(self):
        item = {'answers': ["haven't read"]}
        self.assertEqual(grammar.quick_verdict(item, "Haven’t read."), 'correct')
        self.assertIsNone(grammar.quick_verdict(item, 'didnt read'))


class FunFeaturesTest(ApiTestCase):
    def test_series_memory_flows_into_next_episode(self):
        ser = self.post('/api/series', {'premise_key': 'new_job'}).json()
        self.assertEqual(len(ser['episodes']), 8)
        self.assertEqual(ser['next'], 1)
        first = self.post(f'/api/series/{ser["id"]}/next', {}).json()
        again = self.post(f'/api/series/{ser["id"]}/next', {}).json()
        self.assertEqual(first, again)  # same unfinished episode is reused
        cid = self.post('/api/conversations', {'scenario_id': first['scenario_id']}).json()['id']
        self.assertEqual(
            self.post('/api/conversations', {'scenario_id': first['scenario_id']}).json()['id'],
            cid,
        )
        conv = self.finish_with_line(cid)
        self.assertTrue(conv['debrief']['recap_en'])
        ser = self.get(f'/api/series/{ser["id"]}').json()
        self.assertEqual(ser['done'], 1)
        self.assertEqual(ser['next'], 2)
        second = self.post(f'/api/series/{ser["id"]}/next', {}).json()
        self.activate()
        with self.connect() as db:
            scenario = catalog.get_scenario(db, second['scenario_id'])
        self.assertEqual(scenario['memory'], [conv['debrief']['recap_en']])
        self.assertEqual(scenario['partner']['name'], ser['episodes'][1]['partner'])
        self.assertEqual(scenario['episode']['no'], 2)
        # Series episodes do not appear among today's daily scenarios.
        self.assertNotIn(
            second['scenario_id'], [s['id'] for s in self.get('/api/today').json()['scenarios']]
        )
        self.assertEqual(self.get('/api/today').json()['series']['next']['no'], 2)

    def test_retry_compares_with_previous_and_raises_difficulty(self):
        self.post('/api/today/generate', {})
        scenario = self.get('/api/today').json()['scenarios'][0]
        cid = self.post('/api/conversations', {'scenario_id': scenario['id']}).json()['id']
        first = self.finish_with_line(cid)
        self.assertNotIn('previous', first['debrief'])
        rid = self.post(f'/api/conversations/{cid}/retry', {'difficulty': 3}).json()['id']
        self.activate()
        with self.connect() as db:
            self.assertEqual(catalog.get_conversation(db, rid)['difficulty'], 3)
        second = self.finish_with_line(rid, 'I see why they want that, but I have a concern.')
        self.assertEqual(second['debrief']['previous']['conversation_id'], cid)
        self.assertTrue(second['debrief']['progress']['fixed'])
        messages = prompts.roleplay_messages(
            second['scenario'], 'B1', [], difficulty=3, listening=True
        )
        self.assertIn('Be tough', messages[0]['content'])
        self.assertIn('LISTENING CHALLENGE', messages[0]['content'])

    def test_challenges_unlock_by_progress(self):
        challenges = self.get('/api/challenges').json()
        locked = [c for c in challenges['challenges'] if not c['unlocked']]
        self.assertTrue(locked)
        self.assertEqual(
            self.post(f'/api/challenges/{locked[-1]["key"]}/start', {}).status_code, 400
        )
        if challenges['good'] >= 1:
            result = self.post('/api/challenges/refund/start', {}).json()
            self.activate()
            with self.connect() as db:
                conv = catalog.get_conversation(db, result['id'])
            self.assertEqual(conv['difficulty'], 3)
            self.assertEqual(conv['scenario']['challenge'], 'refund')

    def test_story_drill(self):
        sess = self.post('/api/grammar/drill', {'topic': 'present_perfect'}).json()
        self.assertTrue(sess['story']['title_zh'])
        self.assertTrue(all(i['context_zh'] for i in sess['items']))


class HelpersTest(ApiTestCase):
    def test_translate_lookup_and_undelete(self):
        self.post('/api/today/generate', {})
        scenario = self.get('/api/today').json()['scenarios'][0]
        cid = self.post('/api/conversations', {'scenario_id': scenario['id']}).json()['id']
        self.activate()
        with self.connect() as db:
            mid = db.execute(
                "SELECT id FROM messages WHERE conversation_id=? AND role='partner'", (cid,)
            ).fetchone()['id']
        first = self.post(f'/api/messages/{mid}/translate', {}).json()
        self.assertTrue(first['zh'])
        self.assertEqual(self.post(f'/api/messages/{mid}/translate', {}).json(), first)  # cached
        conv = self.get(f'/api/conversations/{cid}').json()
        self.assertEqual(conv['messages'][0]['translation'], first)
        look = self.post('/api/lookup', {
            'text': 'heads-up', 'context': 'So, quick heads-up: the client wants it.',
        }).json()
        self.assertTrue(look['meaning_zh'])
        self.activate()
        with self.connect() as db:
            db.execute(
                "INSERT INTO items(kind, data, saved, due, created_at) "
                "VALUES ('expression', '{}', 1, '2000-01-01', '2000-01-01')"
            )
            iid = db.execute('SELECT max(id) FROM items').fetchone()[0]
        self.assertEqual(self.post(f'/api/items/{iid}', {'deleted': True}).json()['deleted'], 1)
        self.assertEqual(self.post(f'/api/items/{iid}', {'deleted': False}).json()['deleted'], 0)
        self.post(f'/api/items/{iid}', {'deleted': True})  # leave the test database clean
        cfg = self.post('/api/settings', {'onboarded': True, 'brief_open': False}).json()
        self.assertTrue(cfg['onboarded'])
        self.assertFalse(cfg['brief_open'])


class AuthTest(unittest.TestCase):
    """Register, sign in, and keep each account's practice data separate."""

    @classmethod
    def setUpClass(cls):
        cls.class_dir = Path(tempfile.mkdtemp(prefix='parley-auth-tests-'))

    @classmethod
    def tearDownClass(cls):
        set_user(None)
        shutil.rmtree(cls.class_dir, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=self.class_dir))
        reset_runtime(self.tmp)
        self.client = client_for(None)
        self.addCleanup(self.client.close)
        self.addCleanup(set_user, None)
        # Practice data from before accounts existed.
        set_user(None)
        from parley.db.connection import init_db
        init_db()
        from parley.services import scenarios
        scenarios.generate_scenarios(load_config())
        save_config({
            **load_config(), 'provider': 'demo',
            'profile': {'name': 'Old Me'}, 'level': 'B2',
        })

    def call(self, method, path, body=None, token=None):
        self.client.cookies.clear()
        headers = {}
        if token:
            headers['Cookie'] = f'{core_config.SESSION_COOKIE}={token}'
        return self.client.request(method, path, json=body, headers=headers)

    def test_accounts_keep_data_apart(self):
        me = self.call('GET', '/api/auth/me').json()
        self.assertEqual((me['user'], me['has_users']), (None, False))
        self.assertEqual(self.call('GET', '/api/today').status_code, 401)

        # The first account adopts the existing practice data and personal settings.
        response = self.call('POST', '/api/auth/register',
                             {'username': 'carlos', 'password': 'secret123'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['user']['migrated'])
        a = cookie_token(response)
        self.assertEqual(
            self.call('GET', '/api/auth/me', token=a).json()['user']['username'], 'carlos'
        )
        self.assertGreaterEqual(
            len(self.call('GET', '/api/today', token=a).json()['scenarios']), 6
        )
        self.assertEqual(
            self.call('GET', '/api/settings', token=a).json()['profile']['name'], 'Old Me'
        )

        # A second account starts empty, with its own profile, but shares model settings.
        self.assertEqual(self.call('POST', '/api/auth/register',
                                   {'username': 'Carlos', 'password': 'secret123'}).status_code, 400)
        self.assertEqual(self.call('POST', '/api/auth/register',
                                   {'username': 'mia', 'password': '123'}).status_code, 400)
        response = self.call('POST', '/api/auth/register',
                             {'username': 'mia', 'password': 'secret456', 'display_name': 'Mia'})
        self.assertFalse(response.json()['user']['migrated'])
        b = cookie_token(response)
        self.assertEqual(self.call('GET', '/api/history', token=b).json()['conversations'], [])
        self.assertEqual(self.call('GET', '/api/items', token=b).json()['items'], [])
        self.call('POST', '/api/settings',
                  {'profile': {'name': 'Mia'}, 'level': 'A2', 'model': 'demo-2'}, token=b)
        self.assertEqual(
            self.call('GET', '/api/settings', token=a).json()['profile']['name'], 'Old Me'
        )
        self.assertEqual(self.call('GET', '/api/settings', token=a).json()['level'], 'B2')
        self.assertEqual(self.call('GET', '/api/settings', token=a).json()['model'], 'demo-2')

        # One user's conversation is not reachable by the other.
        sid = self.call('GET', '/api/today', token=a).json()['scenarios'][0]['id']
        cid = self.call('POST', '/api/conversations', {'scenario_id': sid}, token=a).json()['id']
        self.assertEqual(self.call('GET', f'/api/conversations/{cid}', token=a).status_code, 200)
        self.assertEqual(self.call('GET', f'/api/conversations/{cid}', token=b).status_code, 404)

        # Sign in, wrong password, sign out.
        self.assertEqual(self.call('POST', '/api/auth/login',
                                   {'username': 'mia', 'password': 'nope'}).status_code, 401)
        response = self.call('POST', '/api/auth/login',
                             {'username': 'MIA', 'password': 'secret456'})
        self.assertEqual(response.json()['user']['display_name'], 'Mia')
        c = cookie_token(response)
        self.call('POST', '/api/auth/logout', {}, token=c)
        self.assertEqual(self.call('GET', '/api/today', token=c).status_code, 401)
        self.assertEqual(self.call('GET', '/api/today', token=b).status_code, 200)
