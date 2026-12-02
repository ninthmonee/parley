"""The optional hard budget stop refuses paid calls before they are made."""

from unittest import mock

from parley.db.connection import connect, now
from parley.providers import llm, tts
from parley.services import usage

from helpers import ApiTestCase, parse_sse


class BudgetStopTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        # A real (non-demo) provider; any network call would fail the test.
        self.post('/api/settings', {'provider': 'deepseek', 'api_key': 'sk-test-0000000000',
                                    'budget_daily': 1})
        patcher = mock.patch.object(llm, '_request', side_effect=AssertionError('provider was called'))
        patcher.start()
        self.addCleanup(patcher.stop)

    def spend(self, cost):
        self.activate()
        with connect() as db:
            db.execute(
                '''INSERT INTO usage_events(kind, task, provider, model, total_tokens, cost, priced,
                   estimated, latency_ms, status, attempts, created_at)
                   VALUES ('llm','roleplay','deepseek','m',100,?,1,0,20,'ok',1,?)''',
                (cost, now()),
            )

    def config(self, **changes):
        self.post('/api/settings', changes)
        return super().config()

    def test_off_by_default_even_when_over_budget(self):
        self.spend(5)
        self.assertIsNone(usage.budget_refusal(self.config(), 'llm'))

    def test_under_budget_is_allowed(self):
        self.spend(0.2)
        self.assertIsNone(usage.budget_refusal(self.config(budget_hard_stop=True), 'llm'))

    def test_over_daily_budget_refuses_text_calls_with_402(self):
        self.spend(1.5)
        self.post('/api/settings', {'budget_hard_stop': True})
        response = self.post('/api/lookup', {'text': 'deadline', 'context': 'The deadline is Friday.'})
        self.assertEqual(response.status_code, 402, response.text)
        self.assertEqual(response.json()['code'], 'budget_exceeded')
        self.assertIn('每日预算', response.json()['error'])

    def test_over_monthly_budget_is_reported_as_monthly(self):
        self.spend(3)
        message = usage.budget_refusal(self.config(budget_hard_stop=True, budget_daily=0, budget_monthly=2), 'llm')
        self.assertIn('每月预算', message)

    def test_streamed_turn_is_refused_and_the_line_dropped(self):
        self.post('/api/settings', {'provider': 'demo'})
        cid = self.new_conversation()
        before = self.message_count(cid)
        self.spend(1.5)
        self.post('/api/settings', {'provider': 'deepseek', 'budget_hard_stop': True})
        events = parse_sse(self.post(f'/api/conversations/{cid}/say', {'text': 'Hello there'}).text)
        self.assertEqual(events[-1]['type'], 'error')
        self.assertEqual(events[-1]['code'], 'budget_exceeded')
        self.assertEqual(self.message_count(cid), before)

    def test_speech_is_refused_too(self):
        self.spend(1.5)
        self.post('/api/settings', {'budget_hard_stop': True, 'tts_provider': 'openai',
                                    'tts_api_key': 'sk-tts-0000000000'})
        with mock.patch.object(tts, '_post', side_effect=AssertionError('provider was called'), create=True):
            response = self.post('/api/tts', {'text': 'Hello there'})
        self.assertEqual(response.status_code, 402, response.text)
        self.assertEqual(response.json()['code'], 'budget_exceeded')

    def test_demo_model_is_never_blocked(self):
        self.spend(1.5)
        self.post('/api/settings', {'provider': 'demo', 'budget_hard_stop': True})
        response = self.post('/api/lookup', {'text': 'deadline', 'context': 'The deadline is Friday.'})
        self.assertEqual(response.status_code, 200, response.text)
