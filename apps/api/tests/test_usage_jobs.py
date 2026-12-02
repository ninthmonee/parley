"""Usage/cost aggregation and persisted scenario generation jobs."""

import json
import time

from parley.db.connection import now
from parley.services import scenarios, usage

from helpers import ApiTestCase


class UsageSummaryTest(ApiTestCase):
    def test_summary_aggregates_costs_and_marks_unpriced(self):
        self.activate()
        usage.record_usage({
            'provider': 'custom', 'model': 'mystery-model', 'task': 'roleplay',
            'prompt_tokens': 1000, 'completion_tokens': 100,
        }, job_id='job-unpriced')
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'debrief',
            'prompt_tokens': 1_000_000, 'completion_tokens': 500_000,
        }, job_id='job-priced')
        usage.record_usage({
            'kind': 'tts', 'provider': 'doubao', 'model': 'doubao-seed-tts-3.0',
            'task': 'tts', 'chars': 1_000_000,
        }, job_id='job-tts')

        with self.connect() as db:
            rows = db.execute(
                "SELECT job_id FROM usage_events WHERE job_id LIKE 'job-%' ORDER BY id"
            ).fetchall()
        self.assertEqual([r['job_id'] for r in rows], ['job-unpriced', 'job-priced', 'job-tts'])

        data = self.get('/api/usage/summary?days=30').json()
        totals = data['totals']
        self.assertGreaterEqual(totals['calls'], 3)
        self.assertGreater(totals['llm_cost'], 0)
        self.assertGreater(totals['tts_cost'], 0)
        self.assertGreaterEqual(totals['priced_calls'], 2)
        self.assertEqual(totals['unpriced_calls'], 1)
        self.assertEqual(totals['unpriced'], 1)

        mystery = next(m for m in data['by_model'] if m['model'] == 'mystery-model')
        self.assertIsNone(mystery['cost'])
        self.assertEqual(mystery['calls'], 1)
        self.assertEqual(mystery['unpriced'], 1)
        deepseek = next(m for m in data['by_model'] if m['model'] == 'deepseek-chat')
        self.assertGreater(deepseek['cost'], 0)
        tts = next(m for m in data['by_model'] if m['model'] == 'doubao-seed-tts-3.0')
        self.assertGreater(tts['tts_cost'], 0)

        for bucket in data['by_task'] + data['by_day']:
            self.assertIn('calls', bucket)
            self.assertIn('cost', bucket)
            self.assertIn('unpriced', bucket)
        task = next(t for t in data['by_task'] if t['task'] == 'roleplay')
        self.assertIsNone(task['cost'])
        self.assertEqual(task['unpriced'], 1)

        recent = data['recent']
        self.assertTrue(any(r['job_id'] == 'job-priced' for r in recent))

    def test_conversation_usage_exposes_model_and_task_costs(self):
        cid = self.new_conversation()
        self.activate()
        usage.record_usage({
            'provider': 'deepseek', 'model': 'deepseek-chat', 'task': 'roleplay',
            'prompt_tokens': 500_000, 'completion_tokens': 250_000,
        }, cid)
        usage.record_usage({
            'provider': 'custom', 'model': 'mystery-model', 'task': 'hint',
            'prompt_tokens': 10, 'completion_tokens': 2,
        }, cid)

        conv = self.get(f'/api/conversations/{cid}').json()
        current = conv['usage']
        self.assertIn('llm_cost', current)
        self.assertIn('tts_cost', current)
        self.assertEqual(current['unpriced'], 1)
        self.assertTrue(current['tasks'])
        for item in current['tasks']:
            self.assertIn('calls', item)
            self.assertIn('cost', item)
            self.assertIn('unpriced', item)
        for item in current['models']:
            self.assertIn('calls', item)
            self.assertIn('cost', item)
            self.assertIn('unpriced', item)
        roleplay = next(t for t in current['tasks'] if t['task'] == 'roleplay')
        self.assertGreater(roleplay['cost'], 0)
        hint = next(t for t in current['tasks'] if t['task'] == 'hint')
        self.assertIsNone(hint['cost'])


class GenerationJobTest(ApiTestCase):
    def wait_job(self, job_id, timeout=15):
        deadline = time.time() + timeout
        current = self.get(f'/api/jobs/{job_id}').json()
        while time.time() < deadline and current['status'] in ('queued', 'running'):
            time.sleep(.05)
            current = self.get(f'/api/jobs/{job_id}').json()
        return current

    def test_async_job_persists_result_stages_and_job_usage(self):
        job = self.post('/api/today/generate/async', {}).json()
        self.assertEqual([s['key'] for s in job['stages']],
                         ['profile', 'generating', 'validating', 'saving', 'done'])
        current = self.wait_job(job['id'])
        self.assertEqual(current['status'], 'done')
        self.assertEqual(current['stage'], 'done')
        self.assertEqual(current['progress'], 100)
        self.assertGreaterEqual(current['created_count'], 1)
        self.assertGreaterEqual(current['elapsed_seconds'], 0)
        self.assertTrue(all(s['state'] == 'done' for s in current['stages']))

        self.activate()
        with self.connect() as db:
            row = db.execute(
                'SELECT * FROM generation_jobs WHERE id=?', (job['id'],)
            ).fetchone()
            used = db.execute(
                'SELECT COUNT(*) FROM usage_events WHERE job_id=?', (job['id'],)
            ).fetchone()[0]
        self.assertIsNotNone(row)
        self.assertEqual(len(json.loads(row['result'])), current['created_count'])
        self.assertGreater(used, 0)

        # A service restart loses the cache but the finished job is still readable.
        scenarios.GENERATION_JOBS.clear()
        again = self.get(f'/api/jobs/{job["id"]}').json()
        self.assertEqual(again['status'], 'done')
        self.assertEqual(again['created_count'], current['created_count'])
        active = self.get('/api/jobs/active').json()
        self.assertIsNotNone(active['job'])
        self.assertEqual(active['job']['id'], job['id'])

    def test_active_endpoint_and_duplicate_start_use_database(self):
        self.assertEqual(self.get('/api/jobs/active').json(), {'job': None})
        self.activate()
        stamp = now()
        with self.connect() as db:
            db.execute(
                '''INSERT INTO generation_jobs(id, user_id, status, stage, progress, message,
                   error, created_at, updated_at, finished_at, created_count, replace_requested, result)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('existing-job', self.user['id'], 'queued', 'queued', 0, '排队中',
                 None, stamp, stamp, None, 0, 1, None),
            )
        started = self.post('/api/today/generate/async', {}).json()
        self.assertEqual(started['id'], 'existing-job')
        active = self.get('/api/jobs/active').json()['job']
        self.assertEqual(active['id'], 'existing-job')

        self.assertEqual(scenarios.recover_generation_jobs(), 1)
        with self.connect() as db:
            row = db.execute(
                'SELECT * FROM generation_jobs WHERE id=?', ('existing-job',)
            ).fetchone()
        self.assertEqual(row['status'], 'error')
        self.assertIn('重启', row['message'])
        self.assertTrue(row['error'])
        self.assertTrue(row['finished_at'])
        recovered = self.get('/api/jobs/existing-job').json()
        self.assertEqual(recovered['status'], 'error')
        self.assertEqual(self.get('/api/jobs/active').json()['job']['id'], 'existing-job')

    def test_replace_requested_is_saved(self):
        job = self.post('/api/today/generate/async', {'replace': True}).json()
        self.activate()
        with self.connect() as db:
            row = db.execute(
                'SELECT replace_requested FROM generation_jobs WHERE id=?', (job['id'],)
            ).fetchone()
        self.assertEqual(row['replace_requested'], 1)
        self.wait_job(job['id'])
