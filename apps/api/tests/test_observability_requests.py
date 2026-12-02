"""Request IDs: response header, log line, usage attribution and crash reports."""

from unittest import mock

from parley.services import usecases

from helpers import ApiTestCase


class RequestIdTest(ApiTestCase):
    def test_every_response_carries_an_id_and_a_sane_client_id_is_kept(self):
        generated = self.get('/api/health').headers['x-request-id']
        self.assertRegex(generated, r'^[0-9a-f]{16}$')
        kept = self.get('/api/health', headers={'X-Request-ID': 'client-trace-1234'})
        self.assertEqual(kept.headers['x-request-id'], 'client-trace-1234')
        replaced = self.get('/api/health', headers={'X-Request-ID': 'bad id\nwith newline'})
        self.assertNotEqual(replaced.headers['x-request-id'], 'bad id\nwith newline')

    def test_api_requests_are_logged_with_id_status_and_time(self):
        with self.assertLogs('parley', 'INFO') as logs:
            response = self.get('/api/history', headers={'X-Request-ID': 'trace-history-01'})
        line = next(entry for entry in logs.output if 'path=/api/history' in entry)
        self.assertIn('id=trace-history-01', line)
        self.assertIn(f'status={response.status_code}', line)
        self.assertRegex(line, r'ms=\d')

    def test_model_calls_are_stored_with_the_request_that_made_them(self):
        self.post('/api/lookup', {'text': 'deadline', 'context': 'The deadline is Friday.'},
                  headers={'X-Request-ID': 'trace-lookup-01'})
        self.activate()
        with self.connect() as db:
            ids = {row[0] for row in db.execute('SELECT request_id FROM usage_events')}
        self.assertIn('trace-lookup-01', ids)

    def test_unexpected_errors_become_json_500_with_the_id(self):
        with mock.patch.object(usecases, 'history', side_effect=RuntimeError('boom')):
            with self.assertLogs('parley', 'ERROR') as logs:
                response = self.client.get('/api/history', headers={'X-Request-ID': 'trace-crash-001'})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['request_id'], 'trace-crash-001')
        self.assertIn('trace-crash-001', response.json()['error'])
        self.assertEqual(response.headers['x-request-id'], 'trace-crash-001')
        self.assertTrue(any('RuntimeError: boom' in entry for entry in logs.output))
