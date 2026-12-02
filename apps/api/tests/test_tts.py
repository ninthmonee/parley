"""Speech provider tests. The provider HTTP calls are stubbed, so no port is opened."""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

from parley.content import demo, prompts
from parley.providers import tts


class FakeResponse:
    def __init__(self, body, content_type='audio/mpeg'):
        self._body = body
        self.headers = {'Content-Type': content_type}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSpeechService:
    """Captures provider requests and returns canned audio/voice data."""

    def __init__(self):
        self.calls = []

    def urlopen(self, request, timeout=None, context=None):
        parsed = urlparse(request.full_url)
        body = json.loads(request.data.decode('utf-8')) if request.data else None
        headers = {key.lower(): value for key, value in request.header_items()}
        self.calls.append({
            'method': request.get_method(), 'path': parsed.path, 'query': parsed.query,
            'body': body, 'headers': headers,
        })
        if parsed.path == '/v1/voices':
            voices = [
                {'voice_id': 'f1', 'name': 'Amy',
                 'labels': {'gender': 'female', 'accent': 'american'}},
                {'voice_id': 'm1', 'name': 'Bob',
                 'labels': {'gender': 'male', 'accent': 'american'}},
                {'voice_id': 'm2', 'name': 'Carl',
                 'labels': {'gender': 'male', 'accent': 'british'}},
            ]
            return FakeResponse(json.dumps({'voices': voices}).encode(), 'application/json')
        if parsed.path.startswith('/api/v3/text-to-speech/'):
            frames = [
                {'event': 'ready', 'session_id': 'test'},
                {'event': 'audio', 'audio': base64.b64encode(b'ID3fake-').decode()},
                {'event': 'audio', 'audio': base64.b64encode(b'mp3').decode()},
                {'event': 'final', 'is_final': True},
            ]
            data = ('\n'.join(json.dumps(frame) for frame in frames) + '\n').encode()
            return FakeResponse(data, 'application/x-ndjson')
        return FakeResponse(b'ID3fake-mp3', 'audio/mpeg')


class TTSTest(unittest.TestCase):
    def setUp(self):
        self.service = FakeSpeechService()
        patcher = mock.patch.object(tts.urllib.request, 'urlopen', self.service.urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cache = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, self.cache, True)

    def test_openai_compatible_with_instructions_and_cache(self):
        base = 'https://speech.example/v1'
        cfg = {
            'tts_provider': 'openai', 'tts_base_url': base, 'tts_model': 'gpt-4o-mini-tts',
            'tts_female': 'marin,coral', 'tts_male': 'cedar,ash',
            'base_url': base, 'api_key': 'sk-chat', 'rate': 1.0,
        }
        dana = {
            'kind': 'partner', 'name': 'Dana', 'gender': 'female',
            'role': 'a manager', 'voice': 'Warm, rushed.',
        }
        audio, mime = tts.cached(cfg, 'Hey [sighs] okay.', dana, self.cache)
        self.assertEqual(audio, b'ID3fake-mp3')
        self.assertEqual(mime, 'audio/mpeg')
        call = self.service.calls[0]
        self.assertEqual(call['path'], '/v1/audio/speech')
        self.assertIn(call['body']['voice'], ('marin', 'coral'))
        self.assertEqual(call['body']['input'], 'Hey okay.')
        self.assertIn('Warm, rushed.', call['body']['instructions'])
        self.assertEqual(call['headers']['authorization'], 'Bearer sk-chat')
        tts.cached(cfg, 'Hey [sighs] okay.', dana, self.cache)
        self.assertEqual(len(self.service.calls), 1)  # served from cache
        # Same character always gets the same voice; the male pool is separate.
        self.assertEqual(tts.pick_voice(cfg, dana), tts.pick_voice(cfg, dict(dana)))
        self.assertIn(
            tts.pick_voice(cfg, {'kind': 'partner', 'name': 'Marcus', 'gender': 'male'}),
            ('cedar', 'ash'),
        )

    def test_elevenlabs_request_and_voice_listing(self):
        cfg = {
            'tts_provider': 'elevenlabs', 'tts_base_url': 'https://voice.example',
            'tts_model': 'eleven_v3', 'tts_api_key': 'xi-key',
            'tts_female': 'f1', 'tts_male': 'm1', 'tts_tags': True, 'rate': 1.0,
        }
        tts.synthesize(cfg, '[laughs] No way!',
                       {'kind': 'partner', 'name': 'Sam', 'gender': 'male'})
        call = self.service.calls[0]
        self.assertTrue(call['path'].startswith('/v1/text-to-speech/m1'))
        self.assertEqual(call['headers']['xi-api-key'], 'xi-key')
        self.assertEqual(call['body']['text'], '[laughs] No way!')  # tags kept for v3
        self.assertEqual(call['body']['model_id'], 'eleven_v3')
        listed = tts.list_voices(cfg)
        self.assertEqual(listed['female'], 'f1')
        self.assertEqual(listed['male'], 'm1,m2')

    def test_siliconflow_voice_prefix_and_missing_key(self):
        cfg = {
            'tts_provider': 'siliconflow', 'tts_base_url': 'https://sf.example/v1',
            'tts_model': 'FunAudioLLM/CosyVoice2-0.5B',
            'tts_female': 'anna', 'tts_male': 'alex', 'tts_api_key': 'k', 'rate': 1.2,
        }
        tts.synthesize(cfg, 'Hello.', {'kind': 'coach'})
        self.assertEqual(
            self.service.calls[0]['body']['voice'], 'FunAudioLLM/CosyVoice2-0.5B:anna'
        )
        self.assertEqual(self.service.calls[0]['body']['speed'], 1.2)
        with self.assertRaises(tts.TTSError):
            tts.synthesize({**cfg, 'tts_api_key': ''}, 'Hello.', {'kind': 'coach'})

    def test_deepseek_reuses_chat_key(self):
        cfg = {
            'tts_provider': 'deepseek', 'tts_base_url': 'https://api.deepseek.com',
            'tts_female': 'stella', 'tts_male': 'tide',
            'base_url': 'https://api.deepseek.com', 'api_key': 'sk-ds', 'rate': 1.0,
        }
        tts.synthesize(cfg, '[sighs] Sure.',
                       {'kind': 'partner', 'name': 'Marcus', 'gender': 'male'})
        call = self.service.calls[0]
        self.assertEqual(call['path'], '/v1/tools/tts')
        self.assertEqual(call['body'], {
            'text': 'Sure.', 'voice_id': 'tide', 'format': 'wav', 'filter_markdown': False,
        })
        self.assertEqual(call['headers']['authorization'], 'Bearer sk-ds')

    def test_doubao_streamed_audio_and_voice_settings(self):
        cfg = {
            'tts_provider': 'doubao', 'tts_base_url': 'https://voice.example',
            'tts_model': 'doubao-seed-tts-3.0', 'tts_api_key': 'volc-key',
            'tts_female': 'multi_female_jenny_v3_uranus_bigtts',
            'tts_male': 'multi_male_jamie_v3_uranus_bigtts', 'rate': 1.2,
        }
        audio, mime = tts.synthesize(cfg, 'Hello there.', {
            'kind': 'partner', 'name': 'Dana', 'gender': 'female', 'voice': 'Warm.',
        })
        self.assertEqual(audio, b'ID3fake-mp3')
        self.assertEqual(mime, 'audio/mpeg')
        call = self.service.calls[-1]
        self.assertIn(
            '/api/v3/text-to-speech/multi_female_jenny_v3_uranus_bigtts/streaming',
            call['path'],
        )
        self.assertEqual(call['headers']['x-api-key'], 'volc-key')
        self.assertEqual(call['body']['model_id'], 'doubao-seed-tts-3.0')
        self.assertEqual(call['body']['voice_settings']['speed'], 1.2)
        self.assertIn('Warm.', call['body']['voice_settings']['instructions'][0])

    def test_tags_and_genders(self):
        self.assertEqual(tts.strip_tags('[hesitates] Well, [chuckles] maybe.'), 'Well, maybe.')
        self.assertEqual(tts.guess_gender('Linda'), 'female')
        scenario = prompts.clean_scenario(demo.SCENARIOS[0])
        self.assertEqual(scenario['partner']['gender'], 'female')
        self.assertIn('[sighs]', prompts.roleplay_system(scenario, 'B1', tags=True))
        self.assertNotIn('[sighs]', prompts.roleplay_system(scenario, 'B1', tags=False))
