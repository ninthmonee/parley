"""Scoring calibration and long-conversation context budgets."""

from unittest import mock

from parley.content import prompts
from parley.core.settings import load_config
from parley.db.connection import now
from parley.providers import llm
from parley.services import catalog, context_budget

from helpers import ApiTestCase, parse_sse


class ScoringTest(ApiTestCase):
    def test_calibration_caps_inconsistent_model_scores(self):
        history = [
            {'role': 'user', 'content': 'I am agree with the plan.'},
            {'role': 'partner', 'content': 'Okay, but what about testing?'},
            {'role': 'user', 'content': 'We can to ship it next week.'},
            {'role': 'partner', 'content': 'That sounds risky.'},
            {'role': 'user', 'content': 'I think we should maybe wait.'},
            {'role': 'user', 'content': 'The test not finish yet.'},
        ]
        corrections = [
            {'original': f'bad line {i}', 'corrected': f'good line {i}', 'type': 'tense'}
            for i in range(8)
        ]
        raw = {
            'task': {
                'achieved': 'partial',
                'summary_zh': '部分完成',
                'criteria': [{'text_zh': '提出方案', 'met': False}],
            },
            'scores': {'task': 96, 'grammar': 96, 'naturalness': 96, 'tone': 96},
            'corrections': corrections,
            'upgrades': [{'original': 'bad', 'better': 'better'}] * 3,
            'tone': [{'note_zh': '太直接'}] * 2,
        }
        data = prompts.clean_debrief(raw, history)
        self.assertLessEqual(data['scores']['task'], 79)
        self.assertLessEqual(data['scores']['grammar'], 55)
        self.assertLessEqual(data['scores']['naturalness'], 82)
        self.assertEqual(data['score_meta']['rubric_version'], prompts.RUBRIC_VERSION)
        self.assertEqual(data['score_meta']['signals']['learner_turns'], 4)
        self.assertEqual(data['score_meta']['signals']['criteria_ratio'], 0.0)
        self.assertTrue(data['score_meta']['adjustments'])
        self.assertLessEqual(data['score_meta']['confidence'], 2)

    def test_clean_attempt_has_a_grammar_floor(self):
        history = [
            {'role': 'user', 'content': 'I understand the concern and I have a proposal.'},
            {'role': 'partner', 'content': 'Go on.'},
            {'role': 'user', 'content': 'We could ship the core features first.'},
            {'role': 'partner', 'content': 'That works.'},
            {'role': 'user', 'content': 'I will confirm the dates with the client.'},
        ]
        raw = {
            'task': {
                'achieved': 'yes',
                'criteria': [{'met': True}, {'met': True}, {'met': True}],
            },
            'scores': {'task': 82, 'grammar': 52, 'naturalness': 78, 'tone': 84},
            'corrections': [],
            'upgrades': [],
            'tone': [],
        }
        data = prompts.clean_debrief(raw, history)
        self.assertEqual(data['scores']['grammar'], 70)
        self.assertGreaterEqual(data['scores']['task'], 70)


class ContextBudgetTest(ApiTestCase):
    def _fill_conversation(self, cid, count=70):
        self.activate()
        with self.connect() as db:
            for index in range(count):
                role = 'user' if index % 2 == 0 else 'partner'
                content = (
                    f'Turn {index}: we discussed the launch date, testing scope and who would '
                    'confirm the final plan with the client. ' * 3
                )
                db.execute(
                    "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?,?,?,?)",
                    (cid, role, content, now()),
                )
            return catalog.get_conversation(db, cid)

    def test_trim_history_keeps_recent_turns(self):
        messages = [
            {'id': index, 'role': 'user' if index % 2 else 'partner',
             'content': f'Message {index} ' + ('detail ' * 60)}
            for index in range(30)
        ]
        recent, dropped = context_budget.trim_history(messages, 500, 350, 6)
        self.assertGreater(dropped, 0)
        self.assertGreaterEqual(len(recent), 6)
        self.assertEqual(recent[-1]['id'], messages[-1]['id'])
        self.assertLessEqual(sum(context_budget.message_tokens(m) for m in recent), 650)

    def test_rolling_summary_is_cached_and_reused(self):
        cid = self.new_conversation()
        conv = self._fill_conversation(cid)
        calls = []

        def fake_complete(cfg, messages, **kwargs):
            calls.append((messages, kwargs))
            return '- The learner promised to confirm the launch date with the client.'

        with mock.patch.object(llm, 'complete', fake_complete):
            recent, summary, meta = context_budget.prepare_history(
                load_config(), cid, conv, conv['messages'], 'roleplay'
            )
            self.assertEqual(len(calls), 1)
            self.assertTrue(meta['summary_updated'])
            self.assertIn('launch date', summary)
            self.assertLess(len(recent), len(conv['messages']))

            self.activate()
            with self.connect() as db:
                refreshed = catalog.get_conversation(db, cid)
                stored = db.execute(
                    'SELECT summary, summary_upto FROM conversations WHERE id=?', (cid,)
                ).fetchone()
            self.assertGreater(stored['summary_upto'], 0)
            recent2, summary2, meta2 = context_budget.prepare_history(
                load_config(), cid, refreshed, refreshed['messages'], 'roleplay'
            )
            self.assertEqual(len(calls), 1)
            self.assertFalse(meta2['summary_updated'])
            self.assertEqual(summary2, stored['summary'])
            self.assertEqual(recent2[-1]['id'], refreshed['messages'][-1]['id'])

    def test_http_say_uses_compacted_history(self):
        cid = self.new_conversation()
        self._fill_conversation(cid)
        prompts_seen = []

        def fake_complete(cfg, messages, **kwargs):
            return '- Earlier: the learner asked to move the deadline and promised a written plan.'

        def fake_stream(cfg, messages, **kwargs):
            prompts_seen.append(messages)
            yield 'Understood. [[END]]'

        with mock.patch.object(llm, 'complete', fake_complete), \
                mock.patch.object(llm, 'stream', fake_stream):
            response = self.post(
                f'/api/conversations/{cid}/say',
                {'text': 'So, can we confirm the new plan now?'},
            )
        self.assertEqual(response.status_code, 200)
        events = parse_sse(response.text)
        self.assertEqual(events[-1]['type'], 'done')
        system = prompts_seen[0][0]['content']
        self.assertIn('Earlier in this conversation', system)
        self.assertIn('written plan', system)
