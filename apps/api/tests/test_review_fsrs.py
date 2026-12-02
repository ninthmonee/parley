"""Deterministic review checks and FSRS v5 scheduling."""

from datetime import datetime, timedelta
from unittest import mock

from parley.db.connection import today
from parley.providers import llm
from parley.services import review

from helpers import ApiTestCase


class ReviewFsrsTest(ApiTestCase):
    def add_item(self, data, **payload):
        body = {'data': data, **payload}
        response = self.post('/api/items', body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def make_due(self, item_id):
        self.activate()
        with self.connect() as db:
            db.execute("UPDATE items SET due='2000-01-01' WHERE id=?", (item_id,))

    def test_word_check_uses_meaning_and_edit_distance_without_llm_or_usage(self):
        item = self.add_item({'word': 'deadline', 'meaning_zh': '截止日期'})
        self.assertEqual(item['entry_type'], 'word')
        self.assertEqual(item['review']['prompt'], '截止日期')
        self.assertEqual(item['review']['reference'], 'deadline')

        self.activate()
        with self.connect() as db:
            before = db.execute('SELECT COUNT(*) FROM usage_events').fetchone()[0]

        with mock.patch.object(llm, 'complete_json',
                               side_effect=AssertionError('review checks must stay local')):
            exact = self.post('/api/review/check', {
                'id': item['id'], 'mode': 'produce', 'answer': 'Deadline.',
            }).json()
            typo = self.post('/api/review/check', {
                'id': item['id'], 'mode': 'produce', 'answer': 'deadlin',
            }).json()
            wrong = self.post('/api/review/check', {
                'id': item['id'], 'mode': 'produce', 'answer': 'meeting',
            }).json()

        self.assertEqual(exact['verdict'], 'correct')
        self.assertEqual(exact['better'], 'deadline')
        self.assertEqual(exact['matched'], ['deadline'])
        self.assertEqual(exact['missing'], [])
        self.assertEqual(exact['extra'], [])
        self.assertEqual(exact['score'], 1.0)
        self.assertEqual(typo['verdict'], 'close')
        self.assertIn('deadline', typo['missing'])
        self.assertEqual(wrong['verdict'], 'wrong')
        self.assertEqual(wrong['extra'], ['meeting'])

        self.activate()
        with self.connect() as db:
            after = db.execute('SELECT COUNT(*) FROM usage_events').fetchone()[0]
        self.assertEqual(after, before)

    def test_sentence_check_normalizes_text_and_keeps_fix_and_produce_modes(self):
        item = self.add_item({
            'original': 'I am agree with the plan.',
            'corrected': 'I agree with the plan.',
            'type': 'grammar',
            'explanation_zh': 'agree 不需要 am。',
            'practice': {'prompt_zh': '我同意这个计划。', 'answer': 'I agree with the plan.'},
        })
        self.assertEqual(item['entry_type'], 'sentence')
        self.assertEqual(item['kind'], 'mistake')

        fixed = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'fix', 'answer': 'I agree with the plan.',
        }).json()
        unchanged = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'fix', 'answer': 'I am agree with the plan.',
        }).json()
        produced = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'produce', 'answer': 'I agree the plan.',
        }).json()
        wrong = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'produce', 'answer': 'The weather is nice today.',
        }).json()

        self.assertEqual(fixed['verdict'], 'correct')
        self.assertEqual(fixed['matched'], ['i', 'agree', 'with', 'the', 'plan'])
        self.assertEqual(unchanged['verdict'], 'wrong')
        self.assertLessEqual(unchanged['score'], 0.25)
        self.assertEqual(produced['verdict'], 'close')
        self.assertIn('with', produced['missing'])
        self.assertEqual(wrong['verdict'], 'wrong')
        self.assertLess(wrong['score'], 0.5)

    def test_bookmarked_sentence_without_translation_uses_local_cloze(self):
        item = self.add_item({
            'en': 'Hey, thanks for jumping on. The client wants the dashboard live by Friday.',
        })
        self.assertEqual(item['entry_type'], 'sentence')
        self.assertEqual(item['review']['mode'], 'cloze')
        self.assertIn('_____', item['review']['prompt'])
        self.assertNotEqual(item['review']['prompt'], item['review']['reference'])

        _, target = review._cloze(item['data']['en'])
        answer = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'cloze', 'answer': target,
        }).json()
        self.assertEqual(answer['verdict'], 'correct')
        self.assertEqual(answer['matched'], [target])

    def test_common_spoken_variants_are_equivalent_without_llm(self):
        item = self.add_item({'en': 'I am going to call you back.'})
        with mock.patch.object(llm, 'complete_json',
                               side_effect=AssertionError('review checks must stay local')):
            answer = self.post('/api/review/check', {
                'id': item['id'], 'mode': 'produce', 'answer': "I'm gonna call you back.",
            }).json()
        self.assertEqual(answer['verdict'], 'correct')
        self.assertEqual(answer['missing'], [])

        other = self.add_item({'en': 'I cannot make it today.'})
        answer = self.post('/api/review/check', {
            'id': other['id'], 'mode': 'produce', 'answer': 'I can not make it today.',
        }).json()
        self.assertEqual(answer['verdict'], 'correct')

    def test_mistake_review_moves_from_fix_to_translate_to_cloze(self):
        item = self.add_item({
            'original': 'I am agree with the plan.',
            'corrected': 'I agree with the plan.',
            'type': 'grammar',
            'explanation_zh': 'agree 不需要 am。',
            'practice': {
                'prompt_zh': '我同意这个计划。',
                'answer': 'I agree with the plan.',
                'answers': ['I think the plan is a good idea.'],
            },
        })
        self.assertEqual(item['review']['mode'], 'fix')
        self.assertEqual(item['review']['phase'], 'fix')
        self.assertEqual(item['review']['prompt'], 'I am agree with the plan.')
        wrong_phase = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'fix',
            'answer': 'I think the plan is a good idea.',
        }).json()
        self.assertNotEqual(wrong_phase['verdict'], 'correct')

        first = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertEqual(first['stage'], 1)
        items = self.get('/api/items?q=I%20am%20agree').json()['items']
        current = next(i for i in items if i['id'] == item['id'])
        self.assertEqual(current['review']['mode'], 'translate')
        self.assertEqual(current['review']['prompt'], '我同意这个计划。')

        accepted = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'translate',
            'answer': 'I think the plan is a good idea.',
        }).json()
        self.assertEqual(accepted['verdict'], 'correct')

        second = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertEqual(second['stage'], 2)
        items = self.get('/api/items?q=I%20am%20agree').json()['items']
        current = next(i for i in items if i['id'] == item['id'])
        self.assertIn(current['review']['mode'], {'cloze', 'speak'})
        self.assertIn(current['review']['phase'], {'cloze', 'speak'})
        self.assertNotEqual(current['review']['prompt'], 'I am agree with the plan.')
        if current['review']['mode'] == 'cloze':
            self.assertIn('_____', current['review']['prompt'])
        else:
            self.assertEqual(current['review']['prompt'], '我同意这个计划。')
        self.assertNotEqual(current['review']['prompt'], current['review']['reference'])

    def test_deep_mistake_phase_varies_and_accepts_spoken_mode(self):
        item = self.add_item({
            'original': 'I am agree with the plan.',
            'corrected': 'I agree with the plan.',
            'practice': {
                'prompt_zh': '我同意这个计划。',
                'situation_zh': '同事问你对新计划有什么看法。',
                'answer': 'I agree with the plan.',
                'answers': ['I think the plan works.'],
            },
        })
        self.activate()
        with self.connect() as db:
            db.execute("UPDATE items SET stage=2, due='2000-01-01' WHERE id=?", (item['id'],))
        current = next(i for i in self.get('/api/items').json()['items'] if i['id'] == item['id'])
        self.assertIn(current['review']['mode'], {'cloze', 'situation', 'speak'})
        self.assertEqual(current['review']['phase_index'], 3)

        spoken = self.post('/api/review/check', {
            'id': item['id'], 'mode': 'speak', 'answer': 'I think the plan works.',
        }).json()
        self.assertEqual(spoken['verdict'], 'correct')


class FsrsScheduleTest(ApiTestCase):
    def add_word(self, word):
        return self.post('/api/items', {
            'data': {'word': word, 'meaning_zh': '测试词'},
        }).json()

    def test_initial_intervals_and_all_rating_previews(self):
        item = self.add_word('deadline')
        preview = item['fsrs']['preview']
        self.assertEqual(set(preview), {'again', 'hard', 'good', 'easy'})
        self.assertEqual(preview['again']['interval_days'], 0)
        self.assertIn('T', preview['again']['due'])
        self.assertEqual(preview['hard']['interval_days'], 1)
        self.assertEqual(preview['good']['interval_days'], 3)
        self.assertEqual(preview['easy']['interval_days'], 16)

        good = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertEqual(good['interval_days'], 3)
        self.assertEqual(good['state'], 'review')
        self.assertEqual(good['fsrs_state'], 'review')
        self.assertEqual(good['due'],
                         (today() + timedelta(days=3)).isoformat())
        self.assertEqual(set(good['preview']), {'again', 'hard', 'good', 'easy'})
        self.assertGreater(good['stability'], 0)

        later = self.get('/api/items').json()['items']
        stored = next(i for i in later if i['id'] == item['id'])
        self.assertEqual(stored['fsrs']['state'], 'review')
        self.assertEqual(stored['fsrs']['reps'], 1)
        self.assertEqual(stored['fsrs']['scheduled_days'], 3)

    def test_again_returns_ten_minutes_later_then_promotes_to_review(self):
        item = self.add_word('schedule')
        again = self.post('/api/review/rate', {'id': item['id'], 'result': 'again'}).json()
        self.assertEqual(again['state'], 'learning')
        self.assertEqual(again['interval_days'], 0)
        self.assertEqual(again['due'][:10], today().isoformat())
        self.assertIn('T', again['due'])

        good = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertEqual(good['state'], 'review')
        self.assertGreaterEqual(good['interval_days'], 1)

    def test_elapsed_review_grows_stability_and_again_records_a_lapse(self):
        item = self.add_word('stability')
        first = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertEqual(first['lapses'], 0)

        self.activate()
        with self.connect() as db:
            db.execute(
                'UPDATE items SET last_review=? WHERE id=?',
                ((datetime.now() - timedelta(days=3)).isoformat(timespec='seconds'), item['id']),
            )
        second = self.post('/api/review/rate', {'id': item['id'], 'result': 'good'}).json()
        self.assertGreater(second['interval_days'], first['interval_days'])
        self.assertEqual(second['lapses'], 0)

        self.activate()
        with self.connect() as db:
            db.execute(
                'UPDATE items SET last_review=? WHERE id=?',
                ((datetime.now() - timedelta(days=5)).isoformat(timespec='seconds'), item['id']),
            )
        lapse = self.post('/api/review/rate', {'id': item['id'], 'result': 'again'}).json()
        self.assertEqual(lapse['state'], 'relearning')
        self.assertEqual(lapse['lapses'], 1)
        self.assertEqual(lapse['interval_days'], 0)

        self.activate()
        with self.connect() as db:
            row = db.execute(
                'SELECT * FROM reviews WHERE item_id=? ORDER BY id DESC LIMIT 1', (item['id'],)
            ).fetchone()
        self.assertEqual(row['state_before'], 'review')
        self.assertEqual(row['state_after'], 'relearning')
        self.assertLess(row['stability_after'], row['stability_before'])

    def test_repeated_lapses_suspend_a_leech_and_resume_restores_it(self):
        item = self.add_word('leech')
        self.activate()
        with self.connect() as db:
            db.execute(
                '''UPDATE items SET fsrs_state='review', stability=10, reps=7, lapses=7,
                   last_review=?, due='2000-01-01' WHERE id=?''',
                ((datetime.now() - timedelta(days=2)).isoformat(timespec='seconds'), item['id']),
            )

        lapse = self.post('/api/review/rate', {'id': item['id'], 'result': 'again'}).json()
        self.assertEqual(lapse['lapses'], 8)
        self.assertTrue(lapse['suspended'])

        queue = self.get('/api/review?type=word').json()
        self.assertEqual(queue['counts']['word']['due'], 0)
        self.assertEqual(queue['counts']['word']['suspended'], 1)

        resumed = self.post(f'/api/items/{item["id"]}', {'saved': True}).json()
        self.assertFalse(resumed['suspended'])
        self.assertEqual(resumed['due'], (today() + timedelta(days=1)).isoformat())

    def test_schedule_legacy_helper_is_preserved(self):
        self.assertEqual(review.schedule(0, 'good')[0], 1)
        self.assertEqual(review.schedule(3, 'hard')[0], 2)
        self.assertEqual(review.schedule(4, 'again')[0], 0)


class ReviewQueueAndItemsApiTest(ApiTestCase):
    def test_review_queue_filters_by_entry_type_and_reports_counts(self):
        word = self.post('/api/items', {
            'data': {'word': 'deadline', 'meaning_zh': '截止日期'},
        }).json()
        sentence = self.post('/api/items', {
            'data': {'en': 'I agree with the plan.', 'zh': '我同意这个计划。'},
        }).json()
        self.activate()
        with self.connect() as db:
            db.execute("UPDATE items SET due='2000-01-01' WHERE id IN (?,?)",
                       (word['id'], sentence['id']))

        words = self.get('/api/review?type=word').json()
        self.assertEqual([i['id'] for i in words['items']], [word['id']])
        self.assertEqual(words['total'], 1)
        self.assertEqual(words['counts']['word'], {'due': 1, 'total': 1, 'suspended': 0})
        self.assertEqual(words['counts']['sentence'], {'due': 1, 'total': 1, 'suspended': 0})

        sentences = self.get('/api/review?type=sentence').json()
        self.assertEqual([i['id'] for i in sentences['items']], [sentence['id']])
        self.assertEqual(sentences['total'], 1)

        everything = self.get('/api/review').json()
        self.assertEqual(everything['total'], 2)
        self.assertEqual({i['entry_type'] for i in everything['items']}, {'word', 'sentence'})
        self.assertEqual(self.get('/api/review?type=nope').status_code, 400)

    def test_items_api_paginates_searches_filters_and_deduplicates(self):
        first = self.post('/api/items', {
            'data': {'word': 'deadline', 'meaning_zh': '截止日期'},
        }).json()
        duplicate = self.post('/api/items', {
            'data': {'word': 'Deadline', 'meaning_zh': '期限'},
        }).json()
        self.assertEqual(duplicate['id'], first['id'])
        self.post('/api/items', {
            'data': {'en': 'I agree with the plan.', 'zh': '我同意这个计划。'},
        })
        self.post('/api/items', {
            'data': {
                'original': 'I am agree.', 'corrected': 'I agree.',
                'practice': {'prompt_zh': '我同意。', 'answer': 'I agree.'},
            },
        })

        page = self.get('/api/items?limit=2&offset=0').json()
        self.assertEqual(len(page['items']), 2)
        self.assertEqual(page['total'], 3)
        self.assertEqual(page['counts']['all'], 3)
        self.assertEqual(page['counts']['word'], 1)
        self.assertEqual(page['counts']['sentence'], 2)
        self.assertEqual(page['counts']['mistake'], 1)
        self.assertEqual(page['counts']['expression'], 1)
        self.assertIn('error_types', page)

        rest = self.get('/api/items?limit=2&offset=2').json()
        self.assertEqual(len(rest['items']), 1)
        self.assertEqual(self.get('/api/items?limit=500').headers.get('content-type'),
                         'application/json')

        search = self.get('/api/items?q=deadline').json()
        self.assertEqual([i['id'] for i in search['items']], [first['id']])
        self.assertEqual(self.get('/api/items?entry_type=word').json()['total'], 1)
        self.assertEqual(self.get('/api/items?kind=mistake').json()['total'], 1)
        self.assertEqual(self.get('/api/items?kind=expression').json()['total'], 2)

    def test_dedupe_can_promote_an_existing_unsaved_item(self):
        first = self.post('/api/items', {
            'data': {'en': 'Thanks for the heads-up.', 'zh': '谢谢提醒。'},
            'saved': False,
        }).json()
        self.assertFalse(first['saved'])
        again = self.post('/api/items', {
            'data': {'en': 'Thanks for the heads-up.', 'zh': '谢谢提醒。'},
            'saved': True,
        }).json()
        self.assertEqual(again['id'], first['id'])
        self.assertTrue(again['saved'])
