"""Recording retention, single delete and clear-all; stats survive deletion."""

import base64
from datetime import datetime, timedelta

from parley.services import speech

from helpers import ApiTestCase

AUDIO = base64.b64encode(b'\x1aE\xdf\xa3' + b'0' * 2048).decode()


class RecordingsTest(ApiTestCase):
    def record(self, cid, text='I think we should move the meeting.'):
        mid = self.add_user_message(cid, text)
        out = self.post(f'/api/messages/{mid}/speech', {
            'audio_base64': AUDIO, 'mime': 'audio/webm', 'duration_ms': 3000, 'transcript': text,
        })
        self.assertEqual(out.status_code, 200, out.text)
        return out.json()

    def age(self, speech_id, days):
        self.activate()
        with self.connect() as db:
            db.execute('UPDATE speech_attempts SET created_at=? WHERE id=?',
                       ((datetime.now() - timedelta(days=days)).isoformat(timespec='seconds'), speech_id))

    def files(self):
        self.activate()
        folder = speech.speech_dir()
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def test_delete_one_keeps_the_stats(self):
        cid = self.new_conversation()
        clip = self.record(cid)
        self.assertEqual(self.get(clip['audio_url']).status_code, 200)
        self.assertEqual(self.post(f"/api/speech/{clip['id']}/delete", {}).status_code, 200)
        self.assertEqual(self.get(clip['audio_url']).status_code, 404)
        self.assertEqual(self.files(), [])
        self.activate()
        with self.connect() as db:
            row = db.execute('SELECT audio_path, words, wpm FROM speech_attempts WHERE id=?',
                             (clip['id'],)).fetchone()
        self.assertEqual(row['audio_path'], '')
        self.assertGreater(row['wpm'], 0)  # speaking stats survive for trends
        self.assertEqual(self.get('/api/recordings').json()['count'], 0)

    def test_clear_all_removes_files_and_stray_uploads(self):
        cid = self.new_conversation()
        self.record(cid, 'First line here.')
        self.record(cid, 'Second line here.')
        self.activate()
        (speech.speech_dir() / 'leftover.webm.tmp').write_bytes(b'x')
        summary = self.get('/api/recordings').json()
        self.assertEqual(summary['count'], 2)
        self.assertGreater(summary['bytes'], 4000)
        self.assertEqual(self.post('/api/recordings/clear', {}).json()['deleted'], 2)
        self.assertEqual(self.files(), [])
        self.assertEqual(self.get('/api/recordings').json(), {'count': 0, 'bytes': 0, 'retention_days': 0})

    def test_retention_deletes_only_old_recordings(self):
        cid = self.new_conversation()
        old = self.record(cid, 'An old line.')
        self.age(old['id'], 40)
        self.post('/api/settings', {'recording_retention_days': 30})
        fresh = self.record(cid, 'A fresh line.')  # saving a clip applies the setting
        self.assertEqual(self.get(old['audio_url']).status_code, 404)
        self.assertEqual(self.get(fresh['audio_url']).status_code, 200)

    def test_startup_purge_covers_every_account(self):
        cid = self.new_conversation()
        old = self.record(cid, 'An old line.')
        self.age(old['id'], 400)
        self.post('/api/settings', {'recording_retention_days': 365})
        self.assertEqual(speech.purge_all_accounts(), 1)
        self.assertEqual(self.get(old['audio_url']).status_code, 404)

    def test_retention_defaults_to_keeping_and_rejects_odd_values(self):
        self.assertEqual(self.get('/api/settings').json()['recording_retention_days'], 0)
        self.post('/api/settings', {'recording_retention_days': 12})
        self.assertEqual(self.get('/api/settings').json()['recording_retention_days'], 0)

    def test_other_accounts_cannot_delete_my_recording(self):
        from helpers import client_for, make_user
        cid = self.new_conversation()
        clip = self.record(cid)
        _, token = make_user('someone', 'secret456')
        other = client_for(token)
        self.addCleanup(other.close)
        self.assertEqual(other.post(f"/api/speech/{clip['id']}/delete", json={}).status_code, 404)
        self.assertEqual(self.get(clip['audio_url']).status_code, 200)
