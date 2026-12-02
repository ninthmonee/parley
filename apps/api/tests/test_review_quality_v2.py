"""Review-card enrichment and safe notebook deduplication."""

import json
from unittest import mock

from parley.db.connection import now, today
from parley.providers import llm

from helpers import ApiTestCase


class ReviewQualityV2Test(ApiTestCase):
    def insert_item(self, data, *, kind='mistake', entry_type='sentence',
                    saved=1, due=None, origin='debrief', conversation_id=None):
        self.activate()
        with self.connect() as db:
            cur = db.execute(
                '''INSERT INTO items(kind, entry_type, conversation_id, data, error_type,
                   saved, due, created_at, origin) VALUES (?,?,?,?,?,?,?,?,?)''',
                (kind, entry_type, conversation_id,
                 json.dumps(data, ensure_ascii=False),
                 data.get('type') if isinstance(data, dict) else None,
                 saved, due or today().isoformat(), now(), origin),
            )
            return cur.lastrowid

    def mark_reviewed(self, item_id):
        self.activate()
        with self.connect() as db:
            stamp = now()
            db.execute(
                'UPDATE items SET reps=1, stage=1, last_review=? WHERE id=?',
                (stamp, item_id),
            )
            db.execute(
                '''INSERT INTO reviews(item_id, result, reviewed_at, next_due)
                   VALUES (?, 'good', ?, ?)''',
                (item_id, stamp, today().isoformat()),
            )

    def visible_items(self):
        return self.get('/api/items?limit=200').json()['items']

    def test_enrich_complete_card_skips_the_model(self):
        item = self.post('/api/items', {
            'data': {
                'original': 'I am agree with the plan.',
                'corrected': 'I agree with the plan.',
                'type': 'verb_form',
                'explanation_zh': 'agree 不需要 am。',
                'practice': {
                    'prompt_zh': '我同意这个计划。',
                    'answer': 'I agree with the plan.',
                    'answers': ['I agree with the plan.', "I'm on board with the plan."],
                    'situation_zh': '同事提出一个方案，你想表示同意。',
                },
            },
        }).json()

        with mock.patch.object(
            llm, 'complete_json',
            side_effect=AssertionError('a complete card must not call the model'),
        ):
            enriched = self.post(f"/api/items/{item['id']}/enrich").json()

        self.assertEqual(enriched['id'], item['id'])
        self.assertEqual(
            enriched['data']['practice'],
            item['data']['practice'],
        )

    def test_enrich_fills_only_missing_fields_and_deduplicates_answers(self):
        item = self.post('/api/items', {
            'data': {
                'original': 'I have went there.',
                'corrected': 'I have gone there.',
                'type': 'verb_form',
                'explanation_zh': '现在完成时用过去分词。',
                'practice': {
                    'prompt_zh': '我去过那里。',
                    'answer': 'I have gone there.',
                    'answers': ['I have gone there.'],
                },
            },
        }).json()

        calls = []

        def fake_complete(cfg, messages, **kwargs):
            calls.append((cfg, messages, kwargs))
            return {
                'prompt_zh': '模型不应该覆盖原来的中文提示。',
                'answer': 'I have gone there.',
                'answers': [
                    'I have gone there.',
                    "I've been there.",
                    "I've been there.",
                ],
                'situation_zh': '朋友问你有没有去过某个城市，你回答去过。',
            }

        with mock.patch.object(llm, 'complete_json', side_effect=fake_complete):
            response = self.post(f"/api/items/{item['id']}/enrich")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2]['task'], 'review_enrich')
        practice = response.json()['data']['practice']
        self.assertEqual(practice['prompt_zh'], '我去过那里。')
        self.assertEqual(practice['situation_zh'], '朋友问你有没有去过某个城市，你回答去过。')
        self.assertGreaterEqual(len(practice['answers']), 2)
        self.assertLessEqual(len(practice['answers']), 3)
        normalized = [a.lower() for a in practice['answers']]
        self.assertEqual(len(normalized), len(set(normalized)))
        self.assertIn('I have gone there.', practice['answers'])
        self.assertIn("I've been there.", practice['answers'])

    def test_dedupe_keeps_reviewed_saved_card_and_merges_data(self):
        canonical = self.insert_item({
            'original': 'I am agree.',
            'corrected': 'I agree.',
            'type': 'verb_form',
            'explanation_zh': 'agree 是动词。',
            'practice': {
                'prompt_zh': '我同意。',
                'answer': 'I agree.',
                'answers': ['I agree.'],
            },
        }, saved=1)
        self.mark_reviewed(canonical)
        duplicate = self.insert_item({
            'original': 'I am agree.',
            'corrected': 'I agree.',
            'type': 'verb_form',
            'explanation_zh': 'agree 是动词。',
            'practice': {
                'answer': "I'm with you on that.",
                'answers': ["I'm with you on that."],
                'situation_zh': '同事提出一个方案，你想说同意。',
            },
        }, saved=0)

        result = self.post('/api/items/dedupe').json()
        self.assertEqual(result['removed'], 1)
        self.assertEqual(result['remaining'], 1)

        items = self.visible_items()
        self.assertEqual([item['id'] for item in items], [canonical])
        self.assertTrue(items[0]['saved'])
        self.assertEqual(items[0]['reps'], 1)
        self.assertIn(duplicate, self.deleted_ids())
        practice = items[0]['data']['practice']
        self.assertEqual(practice['prompt_zh'], '我同意。')
        self.assertEqual(
            practice['situation_zh'],
            '同事提出一个方案，你想说同意。',
        )
        self.assertIn("I'm with you on that.", practice['answers'])

    def deleted_ids(self):
        self.activate()
        with self.connect() as db:
            return [
                row['id'] for row in db.execute('SELECT id FROM items WHERE deleted=1')
            ]

    def test_dedupe_merges_non_empty_fields_and_accepted_answers(self):
        first = self.insert_item({
            'original': 'He go home.',
            'corrected': 'He goes home.',
            'type': 'agreement',
            'practice': {
                'prompt_zh': '他回家。',
                'answer': 'He goes home.',
                'answers': ['He goes home.'],
            },
        })
        second = self.insert_item({
            'original': 'He go home.',
            'corrected': 'He goes home.',
            'type': 'agreement',
            'explanation_zh': '第三人称单数要加 -s。',
            'practice': {
                'answer': "He's heading home.",
                'answers': ["He's heading home."],
                'situation_zh': '朋友问你弟弟去哪儿了，你回答他回家了。',
            },
        })

        result = self.post('/api/items/dedupe').json()
        self.assertEqual(result['removed'], 1)

        items = self.visible_items()
        self.assertEqual(len(items), 1)
        self.assertIn(items[0]['id'], (first, second))
        data = items[0]['data']
        practice = data['practice']
        self.assertEqual(data['explanation_zh'], '第三人称单数要加 -s。')
        self.assertEqual(practice['prompt_zh'], '他回家。')
        self.assertEqual(practice['situation_zh'], '朋友问你弟弟去哪儿了，你回答他回家了。')
        self.assertEqual(
            set(practice['answers']),
            {'He goes home.', "He's heading home."},
        )

    def test_create_item_auto_dedupes_and_keeps_the_original_id(self):
        original_id = self.insert_item({
            'original': 'She have a car.',
            'corrected': 'She has a car.',
            'type': 'agreement',
            'practice': {
                'prompt_zh': '她有一辆车。',
                'answer': 'She has a car.',
                'answers': ['She has a car.'],
                'situation_zh': '别人问你姐姐有没有车。',
            },
        }, saved=0)

        created = self.post('/api/items', {
            'data': {
                'original': 'She have a car.',
                'corrected': 'She has a car.',
                'type': 'agreement',
                'practice': {
                    'answer': 'She owns a car.',
                    'answers': ['She owns a car.'],
                },
            },
            'saved': True,
        }).json()

        self.assertEqual(created['id'], original_id)
        self.assertTrue(created['saved'])
        self.assertEqual(len(self.visible_items()), 1)
        self.assertEqual(
            set(created['data']['practice']['answers']),
            {'She has a car.', 'She owns a car.'},
        )

    def test_dedupe_leaves_reviewed_duplicates_alone(self):
        first = self.insert_item({
            'original': 'They was late.',
            'corrected': 'They were late.',
            'type': 'agreement',
            'practice': {'prompt_zh': '他们迟到了。', 'answers': ['They were late.'],
                         'situation_zh': '解释他们为什么没赶上。'},
        })
        second = self.insert_item({
            'original': 'They was late.',
            'corrected': 'They were late.',
            'type': 'agreement',
            'practice': {'prompt_zh': '他们迟到了。', 'answers': ['They were late.'],
                         'situation_zh': '解释他们为什么没赶上。'},
        })
        self.mark_reviewed(first)
        self.mark_reviewed(second)

        result = self.post('/api/items/dedupe').json()
        self.assertEqual(result['removed'], 0)
        self.assertEqual(result['remaining'], 2)
