"""Progress page: weekly report, trends, mastery, retention and speech."""

from datetime import timedelta

from parley.db.connection import today

from helpers import ApiTestCase


class ProgressV2Test(ApiTestCase):
    def _conversation(self, scenario_id=None):
        cid = self.new_conversation()
        self.activate()
        with self.connect() as db:
            if scenario_id is not None:
                db.execute(
                    'UPDATE conversations SET scenario_id=? WHERE id=?', (scenario_id, cid)
                )
            db.execute(
                "UPDATE conversations SET status='done', finished_at=? WHERE id=?",
                (today().isoformat() + 'T18:00:00', cid),
            )
            db.execute(
                '''INSERT OR REPLACE INTO debriefs(conversation_id, data, created_at)
                   VALUES (?,?,?)''',
                (cid, '{"scores":{"task":80,"grammar":75,"naturalness":78,"tone":82}}',
                 today().isoformat() + 'T18:00:00'),
            )
        return cid

    def _message(self, cid, text, when):
        self.activate()
        with self.connect() as db:
            return db.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                (cid, text, when),
            ).lastrowid

    def _speech(self, cid, message_id, when, wpm=110, pauses=4, fillers=3):
        self.activate()
        with self.connect() as db:
            db.execute(
                '''INSERT INTO speech_attempts(
                   message_id, conversation_id, audio_path, mime, duration_ms,
                   transcript, words, wpm, pauses, fillers, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (message_id, cid, 'test.webm', 'audio/webm', 4000,
                 'I think we should start now.', 7, wpm, pauses, fillers, when),
            )

    def test_weekly_trends_mastery_retention_and_speech(self):
        cid = self._conversation()
        day = today()
        old = (day - timedelta(days=20)).isoformat() + 'T10:00:00'
        recent = (day - timedelta(days=2)).isoformat() + 'T10:00:00'
        ancient = (day - timedelta(days=60)).isoformat() + 'T10:00:00'
        self.activate()
        with self.connect() as db:
            first = db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','tense',1,?,?)''',
                (cid, (day + timedelta(days=1)).isoformat(), old),
            ).lastrowid
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','tense',1,?,?)''',
                (cid, (day + timedelta(days=1)).isoformat(), recent),
            )
            db.execute(
                '''INSERT INTO items(kind, conversation_id, data, error_type, saved, due, created_at)
                   VALUES ('mistake',?,'{}','article',1,?,?)''',
                (cid, (day + timedelta(days=1)).isoformat(), ancient),
            )
            db.execute(
                '''INSERT INTO reviews(item_id, result, reviewed_at, next_due)
                   VALUES (?,'good',?,?)''',
                (first, (day - timedelta(days=15)).isoformat() + 'T10:00:00',
                 (day + timedelta(days=2)).isoformat()),
            )
            db.execute(
                '''INSERT INTO reviews(item_id, result, reviewed_at, next_due)
                   VALUES (?,'again',?,?)''',
                (first, (day - timedelta(days=1)).isoformat() + 'T10:00:00',
                 (day + timedelta(days=1)).isoformat()),
            )
        msg = self._message(cid, 'I think we should start now.', recent)
        self._speech(cid, msg, recent)

        data = self.get('/api/stats').json()
        weekly = data['weekly']
        self.assertGreaterEqual(weekly['current']['sessions'], 1)
        self.assertGreaterEqual(weekly['current']['mistakes'], 1)
        self.assertGreaterEqual(weekly['current']['reviewed'], 1)

        self.assertEqual(len(data['error_trend']), 8)
        self.assertGreaterEqual(sum(week['total'] for week in data['error_trend']), 2)
        tense = next(item for item in data['mastery']['items'] if item['type'] == 'tense')
        self.assertGreater(tense['days'], 0)
        self.assertIn(tense['status'], ('observing', 'recurring'))
        article = next(item for item in data['mastery']['items'] if item['type'] == 'article')
        self.assertTrue(article['fixed'])

        retention = data['review_retention']
        self.assertEqual(retention['reviewed'], 2)
        self.assertEqual(retention['retained'], 1)
        self.assertAlmostEqual(retention['rate'], 0.5)
        self.assertEqual(len(retention['weeks']), 8)

        self.assertGreaterEqual(data['speech']['samples'], 1)
        self.assertGreater(data['speech']['avg_wpm'], 0)
        session = next(row for row in data['sessions'] if row['conversation_id'] == cid)
        self.assertEqual(session['speech']['samples'], 1)
        self.assertEqual(session['speech']['avg_wpm'], 110.0)
        self.assertTrue(any(
            row['conversation_id'] == cid for row in data['speech_by_conversation']
        ))

    def test_conversation_detail_compares_speech_with_previous_attempt(self):
        first = self._conversation()
        day = today()
        first_msg = self._message(first, 'Let me explain the plan.', day.isoformat() + 'T09:00:00')
        self._speech(first, first_msg, day.isoformat() + 'T09:00:00', wpm=90, pauses=6, fillers=5)

        second = self._conversation()
        second_msg = self._message(second, 'Let me explain the plan clearly.', day.isoformat() + 'T10:00:00')
        self._speech(second, second_msg, day.isoformat() + 'T10:00:00', wpm=120, pauses=2, fillers=1)

        conv = self.get(f'/api/conversations/{second}').json()
        speech = conv['speech']
        self.assertEqual(speech['current']['samples'], 1)
        self.assertEqual(speech['current']['avg_wpm'], 120.0)
        self.assertEqual(speech['previous']['avg_wpm'], 90.0)
        self.assertEqual(speech['previous_conversation_id'], first)
        self.assertEqual(speech['delta']['avg_wpm'], 30.0)
