"""Review v3: daily budgets, calibration, word modes and synonym matching."""

from datetime import datetime, timedelta

from parley.db.connection import now
from parley.services import catalog, review

from helpers import ApiTestCase


class ReviewV3Test(ApiTestCase):
    def add_item(self, data, **payload):
        body = {'data': data, **payload}
        response = self.post('/api/items', body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def set_item(self, item_id, **values):
        self.activate()
        columns = ', '.join(f'{key}=?' for key in values)
        with self.connect() as db:
            db.execute(f'UPDATE items SET {columns} WHERE id=?', (*values.values(), item_id))

    def make_due(self, item_id):
        self.set_item(item_id, due='2000-01-01')

    def test_daily_limits_split_new_and_review_cards(self):
        first = self.add_item({'word': 'deadline', 'meaning_zh': '截止日期'})
        second = self.add_item({'word': 'purchase', 'meaning_zh': '购买'})
        third = self.add_item({'en': 'I agree with the plan.'}, kind='expression')
        fourth = self.add_item({'en': 'Let us begin now.'}, kind='expression')
        for item in (first, second, third, fourth):
            self.make_due(item['id'])
        self.set_item(third['id'], reps=2, fsrs_state='review')

        self.activate()
        with self.connect() as db:
            page = catalog.review_page(db, 'all', {
                'review_new_limit': 1,
                'review_daily_limit': 1,
            })
            self.assertEqual(page['queue_total'], 2)
            self.assertEqual(page['limits']['new_limit'], 1)
            self.assertEqual(page['limits']['review_limit'], 1)
            self.assertEqual(page['limits']['new_due'], 3)
            self.assertEqual(page['limits']['review_due'], 1)
            self.assertEqual(
                {item['entry_type'] for item in page['items']}, {'word', 'sentence'},
            )

            db.execute(
                '''INSERT INTO reviews(item_id, result, reviewed_at, next_due, state_before)
                   VALUES (?, 'good', ?, '2099-01-01', 'new')''',
                (first['id'], now()),
            )
            page = catalog.review_page(db, 'all', {
                'review_new_limit': 1,
                'review_daily_limit': 1,
            })
            self.assertEqual(page['limits']['new_done_today'], 1)
            self.assertEqual(page['limits']['new_remaining'], 0)
            self.assertEqual(page['queue_total'], 1)
            self.assertEqual(page['items'][0]['entry_type'], 'sentence')

    def test_target_retention_changes_preview_intervals(self):
        item = {
            'stability': 50.0, 'difficulty': 5.0, 'reps': 3,
            'fsrs_state': 'review',
            'last_review': (datetime.now() - timedelta(days=10)).isoformat(timespec='seconds'),
        }
        loose = review.preview_ratings(item, target=0.85)['good']
        normal = review.preview_ratings(item, target=0.9)['good']
        strict = review.preview_ratings(item, target=0.95)['good']
        self.assertGreater(loose['interval_days'], normal['interval_days'])
        self.assertLess(strict['interval_days'], normal['interval_days'])

    def test_calibration_suggests_higher_target_when_retention_is_low(self):
        item = self.add_item({'word': 'deadline', 'meaning_zh': '截止日期'})
        self.activate()
        with self.connect() as db:
            for index in range(10):
                db.execute(
                    '''INSERT INTO reviews(item_id, result, reviewed_at, next_due, state_before)
                       VALUES (?, 'again', ?, '2099-01-01', 'review')''',
                    (item['id'], now()),
                )
            result = review.calibration(db, 0.9)
        self.assertEqual(result['samples'], 10)
        self.assertEqual(result['observed_rate'], 0)
        self.assertEqual(result['suggested_target'], 0.92)
        self.assertIn('偏低', result['note_zh'])

        response = self.get('/api/review/calibration')
        self.assertEqual(response.status_code, 200)
        self.assertIn('suggested_target', response.json())

    def test_word_modes_cycle_through_recognition_fill_and_use(self):
        item = self.add_item({
            'headword': 'deadline',
            'meaning_zh': '截止日期',
            'example': 'The deadline is tomorrow.',
            'example_zh': '截止日期是明天。',
        })

        self.set_item(item['id'], reps=1, fsrs_state='review')
        self.activate()
        with self.connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=?', (item['id'],)).fetchone()
            meta = catalog.item_row(row)['review']
        self.assertEqual(meta['mode'], 'recognize')
        self.assertEqual(meta['prompt'], 'deadline')
        self.assertEqual(meta['reference'], '截止日期')
        recognized = review.check(None, {
            'id': item['id'], 'mode': 'recognize', 'answer': '截止日期',
        })
        self.assertEqual(recognized['verdict'], 'correct')

        self.set_item(item['id'], reps=2)
        self.activate()
        with self.connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=?', (item['id'],)).fetchone()
            meta = catalog.item_row(row)['review']
        self.assertEqual(meta['mode'], 'fill')
        self.assertIn('_____', meta['prompt'])
        filled = review.check(None, {
            'id': item['id'], 'mode': 'fill', 'answer': 'deadline',
        })
        self.assertEqual(filled['verdict'], 'correct')

        self.set_item(item['id'], reps=4)
        self.activate()
        with self.connect() as db:
            row = db.execute('SELECT * FROM items WHERE id=?', (item['id'],)).fetchone()
            meta = catalog.item_row(row)['review']
        self.assertEqual(meta['mode'], 'use')
        used = review.check(None, {
            'id': item['id'], 'mode': 'use',
            'answer': 'I need to check the deadline today.',
        })
        self.assertEqual(used['verdict'], 'correct')

    def test_synonym_matching_keeps_unrelated_answers_wrong(self):
        self.activate()
        buy = self.add_item({'en': 'I want to buy it.'}, kind='expression')
        start = self.add_item({'en': 'Let us start now.'}, kind='expression')

        first = review.check(None, {
            'id': buy['id'], 'mode': 'produce', 'answer': 'I want to purchase it.',
        })
        self.assertEqual(first['verdict'], 'correct')

        second = review.check(None, {
            'id': start['id'], 'mode': 'produce', 'answer': 'Let us begin now.',
        })
        self.assertEqual(second['verdict'], 'correct')

        wrong = review.check(None, {
            'id': buy['id'], 'mode': 'produce', 'answer': 'I want to sell it.',
        })
        self.assertNotEqual(wrong['verdict'], 'correct')
