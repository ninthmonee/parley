"""Regression tests for speaking clips, transfer metrics and review prompts."""

import base64
from datetime import timedelta

from parley.content import prompts
from parley.db.connection import now, today

from helpers import ApiTestCase


class LearningLoopTest(ApiTestCase):
    def test_clean_debrief_keeps_variants_and_situation(self):
        out = prompts.clean_debrief({
            'scores': {'task': 70, 'grammar': 60, 'naturalness': 60, 'tone': 80},
            'corrections': [{
                'original': 'I go there yesterday.',
                'corrected': 'I went there yesterday.',
                'type': 'tense',
                'practice': {
                    'prompt_zh': '我昨天去了那里。',
                    'answer': 'I went there yesterday.',
                    'answers': ['I went there yesterday.', 'Yesterday I went there.', 'I went there yesterday.'],
                    'situation_zh': '同事问你昨天的客户拜访。',
                },
            }],
        })
        practice = out['corrections'][0]['practice']
        self.assertEqual(practice['prompt_zh'], '我昨天去了那里。')
        self.assertEqual(practice['situation_zh'], '同事问你昨天的客户拜访。')
        self.assertEqual(practice['answers'], ['I went there yesterday.', 'Yesterday I went there.'])

    def test_transfer_counts_repeated_error_types(self):
        first = self.new_conversation()
        second = self.new_conversation()
        self.activate()
        with self.connect() as db:
            rows = [
                (first, 'tense', (today() - timedelta(days=2)).isoformat() + 'T10:00:00'),
                (second, 'tense', now()),
                (second, 'article', now()),
            ]
            for cid, error_type, created_at in rows:
                db.execute(
                    '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                       VALUES ('mistake',?,?,?,1,?,?)''',
                    (cid, '{}', error_type, (today() + timedelta(days=1)).isoformat(), created_at),
                )
        transfer = self.get('/api/stats').json()['transfer']
        tense = next(row for row in transfer['by_type'] if row['type'] == 'tense')
        self.assertEqual(tense['appearances'], 2)
        self.assertEqual(tense['recurred'], 1)
        self.assertEqual(tense['rate'], 0.5)
        self.assertEqual(transfer['total_mistakes'], 3)
        self.assertEqual(transfer['repeated'], 1)

    def test_speech_upload_is_returned_and_replayable(self):
        cid = self.new_conversation()
        message_id = self.add_user_message(cid, 'Well I mean I think it works.')
        audio = base64.b64encode(b'fake-webm-audio').decode('ascii')
        response = self.post(f'/api/messages/{message_id}/speech', {
            'audio_base64': audio,
            'mime': 'audio/webm',
            'duration_ms': 4000,
            'transcript': 'Well I mean I think it works.',
            'pauses': 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertEqual(saved['duration_ms'], 4000)
        self.assertGreater(saved['wpm'], 0)
        self.assertEqual(saved['fillers'], 1)

        conversation = self.get(f'/api/conversations/{cid}').json()
        message = next(m for m in conversation['messages'] if m['id'] == message_id)
        self.assertEqual(message['speech']['id'], saved['id'])
        replay = self.get(saved['audio_url'])
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.content, b'fake-webm-audio')
