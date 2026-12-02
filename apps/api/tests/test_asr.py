"""Server-side speech recognition through an OpenAI-compatible transcription API."""

import base64
import io
import json
from unittest import mock

from parley.db.connection import connect, now
from parley.providers import asr

from helpers import ApiTestCase

CLIP = b'\x1aE\xdf\xa3' + b'0' * 4096


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class AsrTest(ApiTestCase):
    def use_siliconflow(self, **extra):
        out = self.post('/api/settings', {'asr_provider': 'siliconflow', 'asr_api_key': 'sk-asr-0000000000', **extra})
        self.assertEqual(out.status_code, 200, out.text)
        return out.json()

    def transcribe(self, audio=CLIP):
        return self.post('/api/asr', {'audio_base64': base64.b64encode(audio).decode(), 'mime': 'audio/webm'})

    def test_choosing_a_service_fills_its_address_and_model(self):
        public = self.use_siliconflow()
        self.assertEqual(public['asr_base_url'], 'https://api.siliconflow.cn/v1')
        self.assertEqual(public['asr_model'], 'FunAudioLLM/SenseVoiceSmall')
        self.assertTrue(public['asr_ready'])
        self.assertNotIn('asr_api_key', public)
        self.assertIn('siliconflow', public['asr_presets'])

    def test_turn_is_sent_as_multipart_and_text_comes_back_verbatim(self):
        self.use_siliconflow()
        seen = {}

        def fake_urlopen(request, timeout=None, context=None):
            seen['url'] = request.full_url
            seen['auth'] = request.get_header('Authorization')
            seen['type'] = request.get_header('Content-type')
            seen['body'] = request.data
            return FakeResponse(json.dumps({'text': '<|en|><|NEUTRAL|>I am agree with you.'}).encode())

        with mock.patch.object(asr.urllib.request, 'urlopen', side_effect=fake_urlopen):
            response = self.transcribe()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['text'], 'I am agree with you.')
        self.assertEqual(seen['url'], 'https://api.siliconflow.cn/v1/audio/transcriptions')
        self.assertEqual(seen['auth'], 'Bearer sk-asr-0000000000')
        self.assertTrue(seen['type'].startswith('multipart/form-data; boundary='))
        self.assertIn(b'name="model"\r\n\r\nFunAudioLLM/SenseVoiceSmall', seen['body'])
        self.assertIn(b'filename="speech.webm"', seen['body'])
        self.assertIn(CLIP, seen['body'])
        self.activate()
        with connect() as db:
            tasks = [r[0] for r in db.execute("SELECT task FROM usage_events")]
        self.assertIn('asr', tasks)

    def test_long_turns_are_not_blocked_by_the_request_size_limit(self):
        self.use_siliconflow()
        reply = FakeResponse(json.dumps({'text': 'Okay.'}).encode())
        with mock.patch.object(asr.urllib.request, 'urlopen', return_value=reply):
            response = self.transcribe(b'\x1aE\xdf\xa3' + b'1' * 400_000)
        self.assertEqual(response.status_code, 200, response.text)

    def test_missing_key_and_browser_mode_are_clear_errors(self):
        self.post('/api/settings', {'asr_provider': 'siliconflow'})
        response = self.transcribe()
        self.assertEqual(response.status_code, 502)
        self.assertIn('API key', response.json()['error'])
        self.post('/api/settings', {'asr_provider': 'browser'})
        self.assertIn('浏览器', self.transcribe().json()['error'])

    def test_empty_transcript_asks_to_repeat(self):
        self.use_siliconflow()
        reply = FakeResponse(json.dumps({'text': '  '}).encode())
        with mock.patch.object(asr.urllib.request, 'urlopen', return_value=reply):
            response = self.transcribe()
        self.assertEqual(response.status_code, 422)

    def test_budget_stop_applies(self):
        self.use_siliconflow(budget_daily=1, budget_hard_stop=True)
        self.activate()
        with connect() as db:
            db.execute(
                '''INSERT INTO usage_events(kind, task, provider, model, total_tokens, cost, priced,
                   estimated, latency_ms, status, attempts, created_at)
                   VALUES ('llm','roleplay','deepseek','m',100,2,1,0,20,'ok',1,?)''', (now(),))
        with mock.patch.object(asr.urllib.request, 'urlopen', side_effect=AssertionError('called')):
            response = self.transcribe()
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.json()['code'], 'budget_exceeded')

    def test_unknown_service_is_rejected(self):
        self.assertEqual(self.post('/api/settings', {'asr_provider': 'nope'}).status_code, 400)
