"""Feedback the learner can trust: debrief agrees with live checks, disputes, fair unlocks, listening."""

import json

from parley.content import prompts
from parley.services import conversations, series

from helpers import ApiTestCase


def message(mid, role, content, feedback=None):
    return {'id': mid, 'role': role, 'content': content, 'feedback': feedback}


def debrief(corrections=(), upgrades=()):
    return {'corrections': [dict(c) for c in corrections], 'upgrades': list(upgrades), 'tone': []}


class ReconcileTest(ApiTestCase):
    MESSAGES = [
        message(1, 'partner', 'So, can we ship on Friday?'),
        message(2, 'user', 'I am agree with the plan.',
                {'ok': False, 'corrected': 'I agree with the plan.', 'natural': 'I agree.', 'note_zh': 'agree 是动词'}),
        message(3, 'partner', 'Great. What about testing?'),
        message(4, 'user', 'We need two more days for testing.', {'ok': True, 'corrected': '', 'note_zh': ''}),
        message(5, 'user', 'Could we talk tomorrow?', None),
    ]

    def test_live_correction_missing_from_debrief_is_added(self):
        data = conversations.reconcile_with_live(debrief(), self.MESSAGES)
        self.assertEqual(len(data['corrections']), 1)
        added = data['corrections'][0]
        self.assertEqual(added['source'], 'live')
        self.assertEqual(added['corrected'], 'I agree with the plan.')
        self.assertEqual(added['turn'], 1)

    def test_agreeing_correction_is_not_duplicated(self):
        data = conversations.reconcile_with_live(debrief([
            {'turn': 9, 'original': 'I am agree', 'corrected': 'I agree', 'type': 'verb'},
        ]), self.MESSAGES)
        self.assertEqual(len(data['corrections']), 1)
        self.assertEqual(data['corrections'][0]['source'], 'both')
        self.assertEqual(data['corrections'][0]['turn'], 1)  # absolute turn, not the model's number

    def test_correction_on_a_line_the_live_check_accepted_is_marked(self):
        data = conversations.reconcile_with_live(debrief([
            {'turn': 2, 'original': 'two more days for testing', 'corrected': 'two more days of testing', 'type': 'preposition'},
        ]), self.MESSAGES)
        revised = next(c for c in data['corrections'] if c['original'].startswith('two'))
        self.assertTrue(revised['revises_live'])
        self.assertEqual(revised['turn'], 2)

    def test_style_only_live_note_is_not_turned_into_a_grammar_error(self):
        messages = [message(2, 'user', 'Could we talk tomorrow?',
                            {'ok': False, 'corrected': 'Could we talk tomorrow?', 'note_zh': '可以更自然'})]
        self.assertEqual(conversations.reconcile_with_live(debrief(), messages)['corrections'], [])

    def test_debrief_prompt_shows_the_live_checks(self):
        scenario = self.today()['scenarios'][0]
        text = prompts.debrief_messages(scenario, 'B1', self.MESSAGES)[1]['content']
        self.assertIn('live check shown to the learner: corrected to "I agree with the plan."', text)
        self.assertIn('live check shown to the learner: OK', text)


class DisputeTest(ApiTestCase):
    def test_disputed_correction_leaves_review_and_is_told_to_the_model(self):
        cid = self.new_conversation()
        conv = self.finish_with_line(cid, 'I am agree with you.')
        mistake = next(i for i in conv['items'] if i['kind'] == 'mistake')
        out = self.post(f"/api/items/{mistake['id']}/dispute", {'reason': '口语里可以这么说'})
        self.assertEqual(out.status_code, 200, out.text)

        due = self.get('/api/review').json()
        self.assertNotIn(mistake['id'], [i['id'] for i in due.get('items', [])])
        report = self.get(f'/api/conversations/{cid}').json()['debrief']
        self.assertTrue(any(c.get('disputed') for c in report['corrections']))

        self.activate()
        with self.connect() as db:
            disputes = conversations.recent_disputes(db)
        self.assertEqual(disputes[0]['original'], mistake['data']['original'])
        scenario = self.today()['scenarios'][0]
        prompt = prompts.check_messages(scenario, 'Hi', 'Hello', disputes)[1]['content']
        self.assertIn('Do not flag the same thing again', prompt)
        self.assertIn(mistake['data']['original'], prompt)

    def test_only_mistakes_can_be_disputed(self):
        item = self.post('/api/items', {'data': {'word': 'deadline', 'meaning_zh': '截止日期'}}).json()
        self.assertEqual(self.post(f"/api/items/{item['id']}/dispute", {}).status_code, 404)


class UnlockTest(ApiTestCase):
    def pass_conversation(self, scenario_id, difficulty=2, task=80):
        cid = self.post('/api/conversations', {'scenario_id': scenario_id, 'difficulty': difficulty}).json()['id']
        self.activate()
        with self.connect() as db:
            conversations.save_debrief(db, cid, {'scores': {'task': task, 'grammar': 70, 'naturalness': 70, 'tone': 70},
                                                 'corrections': [], 'expressions': []})
        return cid

    def good(self):
        self.activate()
        with self.connect() as db:
            return series.good_conversations(db)

    def test_repeats_and_easy_mode_do_not_count(self):
        first, second = self.today()['scenarios'][:2]
        self.pass_conversation(first['id'])
        self.pass_conversation(first['id'])          # retry of the same scenario
        self.pass_conversation(second['id'], difficulty=1)  # easy mode
        self.pass_conversation(second['id'], task=60)       # not passed
        self.assertEqual(self.good(), 1)
        self.pass_conversation(second['id'], difficulty=3)
        self.assertEqual(self.good(), 2)


class ListeningTest(ApiTestCase):
    HISTORY = [message(1, 'partner', "It's not really up to me, to be honest."), message(2, 'user', 'I see.')]

    def question(self, **changes):
        q = {'quote': "it's not really up to me", 'question_zh': '这是什么意思？',
             'options_zh': ['他不同意', '不由他决定', '他很忙'], 'answer': 1, 'explain_zh': 'up to me'}
        q.update(changes)
        return q

    def test_valid_questions_are_kept(self):
        out = prompts._listening([self.question()], self.HISTORY)
        self.assertEqual(out[0]['answer'], 1)

    def test_invented_quotes_and_bad_answers_are_dropped(self):
        self.assertEqual(prompts._listening([self.question(quote='The partner never said this')], self.HISTORY), [])
        self.assertEqual(prompts._listening([self.question(answer=5)], self.HISTORY), [])
        self.assertEqual(prompts._listening([self.question(answer=True)], self.HISTORY), [])
        self.assertEqual(prompts._listening([self.question(options_zh=['只有一个'])], self.HISTORY), [])

    def test_debrief_carries_listening_questions(self):
        cid = self.new_conversation()
        for line in ('I think the deadline is too tight.', 'Could we split it into two phases?'):
            self.say(cid, line)
        report = self.post(f'/api/conversations/{cid}/finish', {}).json()['debrief']
        self.assertIn('listening', report)
        for q in report['listening']:
            self.assertIn(q['answer'], range(len(q['options_zh'])))
