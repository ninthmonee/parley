"""Reliability, usage observability and transfer metric tests."""

import json
from datetime import timedelta
from unittest import mock

from parley.db.connection import today
from parley.providers import llm
from parley.services import usage

from helpers import ApiTestCase


class JsonResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode('utf-8')
        self.headers = {'Content-Type': 'application/json'}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class StreamResponse:
    def __init__(self, chunks, error_after=None):
        self._chunks = chunks
        self._error_after = error_after
        self.headers = {'Content-Type': 'text/event-stream'}

    def __iter__(self):
        for chunk in self._chunks:
            yield ('data: ' + json.dumps(chunk) + '\n').encode('utf-8')
        if self._error_after:
            raise self._error_after

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class UsageObservabilityTest(ApiTestCase):
    def test_usage_persists_and_aggregates_latency_status_and_attempts(self):
        self.activate()
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'roleplay',
            'prompt_tokens': 100, 'completion_tokens': 20,
            'latency_ms': 120, 'status': 'ok', 'attempts': 1,
        })
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'debrief',
            'prompt_tokens': 50, 'completion_tokens': 10,
            'latency_ms': 80, 'status': 'error', 'attempts': 3,
        })
        usage.record_usage({
            'kind': 'tts', 'provider': 'doubao', 'model': 'doubao-seed-tts-3.0',
            'task': 'tts', 'chars': 100,
        })

        with self.connect() as db:
            rows = db.execute(
                'SELECT latency_ms, status, attempts FROM usage_events ORDER BY id'
            ).fetchall()
        self.assertEqual(
            [tuple(row) for row in rows],
            [(120, 'ok', 1), (80, 'error', 3), (0, 'ok', 1)],
        )

        data = self.get('/api/usage/summary?days=30').json()
        totals = data['totals']
        self.assertEqual(totals['calls'], 3)
        self.assertEqual(totals['errors'], 1)
        self.assertEqual(totals['success_calls'], 2)
        self.assertAlmostEqual(totals['success_rate'], 0.667)
        self.assertEqual(totals['total_latency_ms'], 200)
        self.assertEqual(totals['avg_latency_ms'], 67)
        self.assertEqual(totals['max_latency_ms'], 120)
        self.assertEqual(totals['attempts'], 5)

        for bucket in data['by_model'] + data['by_task'] + data['by_day']:
            for key in ('errors', 'success_rate', 'avg_latency_ms', 'max_latency_ms'):
                self.assertIn(key, bucket)
        failed = [row for row in data['recent'] if row['status'] == 'error']
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]['attempts'], 3)
        self.assertEqual(failed[0]['latency_ms'], 80)

    def test_conversation_usage_exposes_reliability_fields(self):
        cid = self.new_conversation()
        self.activate()
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'roleplay',
            'prompt_tokens': 100, 'completion_tokens': 20,
            'latency_ms': 150, 'status': 'ok', 'attempts': 2,
        }, cid)
        current = self.get(f'/api/conversations/{cid}').json()['usage']
        self.assertEqual(current['errors'], 0)
        self.assertEqual(current['avg_latency_ms'], 150)
        self.assertEqual(current['attempts'], 2)
        self.assertTrue(current['models'])
        self.assertIn('success_rate', current['models'][0])


class LlmReliabilityTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.cfg = {
            'provider': 'openai', 'base_url': 'https://example.invalid/v1',
            'api_key': 'k', 'model': 'test-model',
        }

    def test_complete_retries_retryable_errors_with_backoff(self):
        events = []
        responses = [
            llm.LLMError('模型服务返回 503。'),
            llm.LLMError('模型服务返回 429。'),
            JsonResponse({
                'choices': [{'message': {'content': 'ok'}}],
                'usage': {'prompt_tokens': 12, 'completion_tokens': 3, 'total_tokens': 15},
            }),
        ]
        with mock.patch.object(llm, '_request', side_effect=responses) as request, \
                mock.patch.object(llm.time, 'sleep') as sleep, \
                llm.capture_usage(events.append):
            text = llm.complete(
                self.cfg, [{'role': 'user', 'content': 'hello'}],
                task='roleplay', model='test-model',
            )
        self.assertEqual(text, 'ok')
        self.assertEqual(request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(all(call.args[0] > 0 for call in sleep.call_args_list))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['status'], 'ok')
        self.assertEqual(events[0]['attempts'], 3)
        self.assertGreaterEqual(events[0]['latency_ms'], 0)
        self.assertEqual(events[0]['total_tokens'], 15)

    def test_complete_records_terminal_failure_without_fake_tokens(self):
        events = []
        with mock.patch.object(
                llm, '_request', side_effect=llm.LLMError('模型服务返回 503。')) as request, \
                mock.patch.object(llm.time, 'sleep'), \
                llm.capture_usage(events.append):
            with self.assertRaises(llm.LLMError):
                llm.complete(
                    self.cfg, [{'role': 'user', 'content': 'hello'}],
                    task='roleplay', model='test-model',
                )
        self.assertEqual(request.call_count, 3)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['status'], 'error')
        self.assertEqual(events[0]['attempts'], 3)
        self.assertEqual(events[0]['total_tokens'], 0)
        self.assertFalse(events[0]['estimated'])

    def test_non_retryable_error_is_not_retried(self):
        with mock.patch.object(
                llm, '_request', side_effect=llm.LLMError('模型服务返回 401。')) as request, \
                mock.patch.object(llm.time, 'sleep') as sleep:
            with self.assertRaises(llm.LLMError):
                llm.complete(
                    self.cfg, [{'role': 'user', 'content': 'hello'}], task='test',
                )
        self.assertEqual(request.call_count, 1)
        self.assertEqual(sleep.call_count, 0)

    def test_json_mode_falls_back_when_response_format_is_rejected(self):
        bodies = []

        def request(_cfg, body, _timeout):
            bodies.append(dict(body))
            if len(bodies) == 1:
                raise llm.LLMError('模型服务返回 400。response_format is not supported')
            return JsonResponse({
                'choices': [{'message': {'content': '{"ok": true}'}}],
                'usage': {'prompt_tokens': 4, 'completion_tokens': 2, 'total_tokens': 6},
            })

        with mock.patch.object(llm, '_request', side_effect=request), \
                mock.patch.object(llm.time, 'sleep'):
            result = llm.complete_json(
                self.cfg, [{'role': 'user', 'content': 'return json'}], task='test',
            )
        self.assertEqual(result, {'ok': True})
        self.assertIn('response_format', bodies[0])
        self.assertNotIn('response_format', bodies[1])

    def test_stream_retries_only_before_the_first_delta(self):
        events = []
        response = StreamResponse([
            {'choices': [{'delta': {'content': 'Hello '}}]},
            {'choices': [{'delta': {'content': 'world'}}]},
            {'choices': [], 'usage': {
                'prompt_tokens': 8, 'completion_tokens': 2, 'total_tokens': 10,
            }},
        ])
        with mock.patch.object(
                llm, '_request',
                side_effect=[llm.LLMError('模型服务返回 502。'), response]) as request, \
                mock.patch.object(llm.time, 'sleep'), \
                llm.capture_usage(events.append):
            pieces = list(llm.stream(
                self.cfg, [{'role': 'user', 'content': 'hi'}],
                task='roleplay', model='test-model',
            ))
        self.assertEqual(''.join(pieces), 'Hello world')
        self.assertEqual(request.call_count, 2)
        self.assertEqual(events[0]['status'], 'ok')
        self.assertEqual(events[0]['attempts'], 2)
        self.assertEqual(events[0]['total_tokens'], 10)

    def test_stream_does_not_restart_after_output(self):
        events = []
        response = StreamResponse(
            [{'choices': [{'delta': {'content': 'partial'}}]}],
            error_after=llm.LLMError('connection reset'),
        )
        with mock.patch.object(llm, '_request', return_value=response) as request, \
                mock.patch.object(llm.time, 'sleep'), \
                llm.capture_usage(events.append):
            stream = llm.stream(
                self.cfg, [{'role': 'user', 'content': 'hi'}], task='roleplay',
            )
            self.assertEqual(next(stream), 'partial')
            with self.assertRaises(llm.LLMError):
                list(stream)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['status'], 'error')
        self.assertEqual(events[0]['attempts'], 1)


class TransferMetricsTest(ApiTestCase):
    def test_expression_reuse_and_richer_error_type_fields(self):
        first = self.new_conversation()
        second = self.new_conversation()
        day = today()
        old = (day - timedelta(days=20)).isoformat() + 'T10:00:00'
        recent = (day - timedelta(days=2)).isoformat() + 'T10:00:00'
        reused_at = (day - timedelta(days=5)).isoformat() + 'T10:00:00'
        self.activate()
        with self.connect() as db:
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, saved, due, created_at)
                   VALUES ('expression',?,?,1,?,?)''',
                (first, json.dumps({'en': 'push back on the deadline'}),
                 (day + timedelta(days=1)).isoformat(), old),
            )
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, saved, due, created_at)
                   VALUES ('expression',?,?,1,?,?)''',
                (first, json.dumps({'en': 'circle back after lunch'}),
                 (day + timedelta(days=1)).isoformat(), old),
            )
            for cid, created_at in ((first, old), (second, recent)):
                db.execute(
                    '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                       VALUES ('mistake',?,'{}','tense',1,?,?)''',
                    (cid, (day + timedelta(days=1)).isoformat(), created_at),
                )
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','article',1,?,?)''',
                (first, (day + timedelta(days=1)).isoformat(),
                 (day - timedelta(days=90)).isoformat() + 'T10:00:00'),
            )
        self.add_user_message(second, 'I need to push back on the deadline tomorrow.', reused_at)

        transfer = self.get('/api/stats').json()['transfer']
        reuse = transfer['expression_reuse']
        self.assertEqual(reuse['total'], 2)
        self.assertEqual(reuse['reused'], 1)
        self.assertEqual(reuse['rate'], 0.5)
        self.assertEqual(reuse['items'][0]['text'], 'push back on the deadline')
        self.assertTrue(reuse['items'][0]['reused'])
        self.assertEqual(reuse['items'][0]['count'], 1)

        tense = next(row for row in transfer['by_type'] if row['type'] == 'tense')
        self.assertEqual(tense['first_at'], old[:10])
        self.assertEqual(tense['last_at'], recent[:10])
        self.assertEqual(tense['status'], 'recurring')
        self.assertIn(tense['days_since'], (2, 3))
        self.assertEqual(tense['recent'], [old[:10], recent[:10]])
        article = next(row for row in transfer['by_type'] if row['type'] == 'article')
        self.assertEqual(article['status'], 'fixed')
        self.assertIn('expression_reuse', transfer)
        self.assertIn('review_recurrence', transfer)
        for key in ('window_days', 'total_mistakes', 'repeated', 'recurrence_rate',
                    'types_tracked', 'types_fixed', 'by_type', 'fixed_types'):
            self.assertIn(key, transfer)

    def test_review_recurrence_uses_review_time_and_later_conversations(self):
        first = self.new_conversation()
        second = self.new_conversation()
        day = today()
        item_created = (day - timedelta(days=20)).isoformat() + 'T10:00:00'
        reviewed_at = (day - timedelta(days=15)).isoformat() + 'T10:00:00'
        later_at = (day - timedelta(days=3)).isoformat() + 'T10:00:00'
        self.activate()
        with self.connect() as db:
            cur = db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','tense',1,?,?)''',
                (first, (day + timedelta(days=1)).isoformat(), item_created),
            )
            db.execute(
                '''INSERT INTO reviews(item_id, result, reviewed_at, next_due)
                   VALUES (?,'good',?,?)''',
                (cur.lastrowid, reviewed_at, (day + timedelta(days=2)).isoformat()),
            )
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','tense',1,?,?)''',
                (second, (day + timedelta(days=1)).isoformat(), later_at),
            )
        transfer = self.get('/api/stats').json()['transfer']
        recurrence = transfer['review_recurrence']
        self.assertGreaterEqual(recurrence['reviewed_items'], 1)
        self.assertGreaterEqual(recurrence['recurrent_items'], 1)
        tense = next(row for row in recurrence['by_type'] if row['type'] == 'tense')
        self.assertEqual(tense['reviewed'], 1)
        self.assertEqual(tense['recurrent'], 1)
        self.assertEqual(tense['rate'], 1.0)
