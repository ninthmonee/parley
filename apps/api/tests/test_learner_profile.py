"""Learner profile and personalised scenario generation contracts."""

import json
from datetime import timedelta
from unittest import mock

from parley.content import demo, prompts
from parley.db.connection import now, today
from parley.providers import llm
from parley.services import learner, scenarios

from helpers import ApiTestCase


class LearnerProfileTest(ApiTestCase):
    def test_profile_has_stable_ui_fields_and_bounded_signals(self):
        conversation_id = self.new_conversation()
        self.activate()
        with self.connect() as db:
            for error_type in ('tense', 'tense', 'tense', 'article'):
                db.execute(
                    '''INSERT INTO items(kind, conversation_id, data, error_type, saved,
                                         deleted, due, created_at)
                       VALUES ('mistake',?,?,?,1,0,?,?)''',
                    (
                        conversation_id, '{}', error_type,
                        (today() - timedelta(days=1)).isoformat(), now(),
                    ),
                )
            db.execute(
                'INSERT INTO debriefs(conversation_id, data, created_at) VALUES (?,?,?)',
                (
                    conversation_id,
                    json.dumps({'scores': {
                        'task': 82, 'grammar': 75, 'naturalness': 70, 'tone': 80,
                    }}),
                    now(),
                ),
            )

        cfg = self.config()
        cfg['level'] = 'B2'
        with self.connect() as db:
            profile = learner.build_profile(db, cfg)

        self.assertEqual(profile['level'], 'B2')
        self.assertTrue(profile['summary_zh'])
        self.assertEqual(profile['focus_types'][0]['type'], 'tense')
        self.assertEqual(profile['focus_types'][0]['label'], '时态')
        self.assertEqual(profile['focus_types'][0]['count'], 3)
        self.assertLessEqual(len(profile['focus_types']), 3)
        self.assertTrue(all(isinstance(item, str) for item in profile['gap_functions']))
        self.assertLessEqual(len(profile['gap_functions']), 3)
        self.assertTrue(1 <= profile['recommended_difficulty'] <= 3)
        self.assertEqual(profile['review_due'], 4)
        self.assertEqual(profile['recent_scores']['task'], 82.0)
        self.assertEqual(profile['recent_session_count'], 1)
        self.assertTrue(profile['reasons'])
        self.assertTrue(all(isinstance(item, str) for item in profile['reasons']))

    def test_scenario_prompt_contains_learner_model_and_keeps_old_signature(self):
        profile = {
            'level': 'B2',
            'profile_summary_zh': 'B2 · 产品经理 · 目标：主持英文评审',
            'focus_types': [{
                'type': 'tense', 'label': '时态', 'count': 4, 'recurrence_rate': 0.5,
            }],
            'recent_functions': [{'key': 'apologise', 'label': '道歉', 'count': 2}],
            'gap_functions': ['协商'],
            'gap_function_details': [{
                'key': 'negotiate', 'label': '协商', 'label_en': 'negotiating', 'count': 0,
            }],
            'grammar_focus': [{'key': 'present_perfect', 'title_en': 'Present perfect'}],
            'recommended_difficulty': 2,
            'review_due': 3,
            'reasons': ['最近时态错误反复出现'],
        }
        messages = prompts.scenario_messages(
            {}, 'B2', 2, 2, ['tense'], ['Old title'], learner_profile=profile,
        )
        text = messages[1]['content']
        self.assertIn('Learner model', text)
        self.assertIn('Recurring errors / weakest skills', text)
        self.assertIn('时态', text)
        self.assertIn('Uncovered communication functions to rotate in', text)
        self.assertIn('negotiating', text)
        self.assertIn('Recommended difficulty: 2/3', text)
        self.assertIn('diversity', text)

        old = prompts.scenario_messages({}, 'B1', 1, 1, [], [], 'a custom request')
        self.assertNotIn('Learner model', old[1]['content'])

    def test_today_page_returns_learner_profile(self):
        data = self.get('/api/today').json()
        profile = data['learner_profile']
        for key in (
            'summary_zh', 'reasons', 'focus_types', 'gap_functions',
            'recommended_difficulty', 'review_due', 'recent_scores',
        ):
            self.assertIn(key, profile)
        self.assertTrue(all(isinstance(item, str) for item in profile['gap_functions']))
        self.assertIn('scenarios', data)

    def test_demo_generation_still_produces_scenarios(self):
        response = self.post('/api/today/generate', {})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertGreaterEqual(response.json()['created'], 6)
        data = self.get('/api/today').json()
        self.assertGreaterEqual(len(data['scenarios']), 6)
        self.assertTrue(data['learner_profile']['summary_zh'])

    def test_generation_passes_profile_to_both_parallel_batches(self):
        self.activate()
        seen = []
        real = llm.complete_json

        def fake(cfg, messages, **kwargs):
            seen.append(messages[1]['content'])
            return {'scenarios': demo.SCENARIOS}

        try:
            with mock.patch.object(llm, 'complete_json', fake):
                ids = scenarios.generate_scenarios(self.config())
        finally:
            llm.complete_json = real

        self.assertEqual(len(seen), 2)
        self.assertTrue(all('Learner model' in text for text in seen))
        self.assertGreaterEqual(len(ids), 6)
