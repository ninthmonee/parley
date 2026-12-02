"""The smart Today plan must stay deterministic, budgeted and actionable."""
from unittest import mock

from parley.db import connection

from helpers import ApiTestCase, client_for


class TodayPlanTest(ApiTestCase):
    def add_due(self, count=1, reps=0):
        self.activate()
        with self.connect() as db:
            for _ in range(count):
                db.execute(
                    '''INSERT INTO items(kind, entry_type, conversation_id, data,
                       error_type, saved, deleted, stage, due, created_at, reps, fsrs_state)
                       VALUES ('mistake', 'sentence', NULL, '{}', 'tense', 1, 0, 0,
                               ?, ?, ?, 'new')''',
                    (connection.now(), connection.now(), reps),
                )

    def plan(self, minutes):
        return self.get(f'/api/today/plan?minutes={minutes}')

    def test_10_minute_plan_has_a_scene_and_stays_in_budget(self):
        self.today()
        data = self.plan(10).json()
        self.assertEqual(data['minutes'], 10)
        self.assertLessEqual(data['total_minutes'], 10)
        kinds = [block['kind'] for block in data['blocks']]
        self.assertIn('scene', kinds)
        self.assertIn('warmup', kinds)
        self.assertTrue(data['next'])

    def test_due_review_is_scheduled_before_the_scene(self):
        self.today()
        self.add_due(6)
        data = self.plan(20).json()
        kinds = [block['kind'] for block in data['blocks']]
        self.assertIn('review', kinds)
        self.assertGreater(data['review_due'], 0)
        self.assertLess(kinds.index('review'), kinds.index('scene'))
        self.assertLessEqual(data['total_minutes'], 20)

    def test_20_minute_plan_includes_grammar_when_available(self):
        self.today()
        self.add_due(4)
        with mock.patch(
            'parley.services.plan.grammar_service.recommended_topics',
            return_value=['agreement'],
        ):
            data = self.plan(20).json()
        kinds = [block['kind'] for block in data['blocks']]
        self.assertIn('grammar', kinds)
        grammar = next(block for block in data['blocks'] if block['kind'] == 'grammar')
        self.assertEqual(grammar['meta']['key'], 'agreement')
        self.assertTrue(grammar['href'].startswith('#topic/'))

    def test_30_minute_plan_uses_the_extra_block(self):
        self.today()
        with mock.patch(
            'parley.services.plan.grammar_service.recommended_topics',
            return_value=['agreement'],
        ):
            data = self.plan(30).json()
        self.assertEqual(data['minutes'], 30)
        self.assertLessEqual(data['total_minutes'], 30)
        self.assertIn('extra', [block['kind'] for block in data['blocks']])

    def test_invalid_minutes_are_rejected(self):
        self.today()
        self.assertEqual(self.plan(15).status_code, 400)

    def test_plan_requires_sign_in(self):
        anon = client_for()
        self.addCleanup(anon.close)
        self.assertEqual(anon.get('/api/today/plan?minutes=20').status_code, 401)
