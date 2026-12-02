"""Regression tests for the large-history optimisations (see tools/benchmark.py)."""

import random
from unittest import mock

from parley.services.stats import overview, transfer

from helpers import ApiTestCase


def brute_force_matches(phrases, messages):
    """The original quadratic definition: later messages that contain the phrase."""
    return [
        [m for m in messages if m['created_at'] > p['created_at'] and transfer._phrase_in(p['phrase'], m['text'])]
        for p in phrases
    ]


class ReuseMatchingTest(ApiTestCase):
    def test_indexed_matching_equals_brute_force(self):
        words = 'make sense could we move the meeting deadline tight split work circle back'.split()
        hits = 0
        for seed in range(200):
            rnd = random.Random(seed)
            stamp = lambda: f'2026-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}T{rnd.randint(0, 23):02d}:00:00'
            phrases = [{'phrase': ' '.join(rnd.choice(words) for _ in range(rnd.randint(1, 4))), 'created_at': stamp()}
                       for _ in range(rnd.randint(0, 12))]
            messages = sorted(
                ({'text': ' '.join(rnd.choice(words) for _ in range(rnd.randint(1, 10))), 'created_at': stamp()}
                 for _ in range(rnd.randint(0, 40))),
                key=lambda m: m['created_at'],
            )
            expected = brute_force_matches(phrases, messages)
            self.assertEqual(transfer.reuse_matches(phrases, messages), expected, seed)
            hits += sum(1 for m in expected if m)
        self.assertGreater(hits, 50)  # the comparison really covered matches

    def test_phrase_must_match_whole_words(self):
        phrases = [{'phrase': 'make sense', 'created_at': '2026-01-01'}]
        messages = [{'text': 'it makes sense', 'created_at': '2026-01-02'},
                    {'text': 'that would make sense now', 'created_at': '2026-01-03'}]
        self.assertEqual(transfer.reuse_matches(phrases, messages), [[messages[1]]])


class PayloadTest(ApiTestCase):
    def finish_two_sessions(self):
        scenarios = self.today()['scenarios']
        for scenario in scenarios[:2]:
            cid = self.post('/api/conversations', {'scenario_id': scenario['id']}).json()['id']
            self.finish_with_line(cid)

    def test_progress_page_sends_recent_sessions_and_the_total(self):
        self.finish_two_sessions()
        with mock.patch.object(overview, 'RECENT_SESSIONS', 1):
            stats = self.get('/api/stats').json()
        self.assertEqual(stats['sessions_total'], 2)
        self.assertEqual(len(stats['sessions']), 1)

    def test_today_page_does_not_compute_the_progress_page(self):
        with mock.patch.object(overview, 'weekly_report', side_effect=AssertionError('not needed')):
            self.assertEqual(self.get('/api/today').status_code, 200)

    def test_review_card_data_is_sent_once(self):
        item = self.post('/api/items', {'data': {'word': 'deadline', 'meaning_zh': '截止日期'}}).json()
        self.assertEqual(set(item['preview']), {'again', 'hard', 'good', 'easy'})
        self.assertNotIn('review_preview', item)
        self.assertNotIn('preview', item['review'])
        self.assertNotIn('ratings', item['review'])
        self.assertNotIn('preview', item['fsrs'])
        self.assertEqual(item['review']['reference'], 'deadline')
