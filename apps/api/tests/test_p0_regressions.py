"""The three P0 regressions called out by the refactor plan."""

import json
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from parley.core import config as core_config
from parley.core.context import set_user
from parley.core.settings import load_config, update_config
from parley.providers import llm
from parley.services import conversations

from helpers import ApiTestCase


class P0RegressionTest(ApiTestCase):
    def test_redebrief_keeps_saved_unreviewed_expression(self):
        cid = self.new_conversation()
        self.add_user_message(cid, 'I am agree with the plan.')
        conv = self.post(f'/api/conversations/{cid}/finish', {}).json()
        expression = next(i for i in conv['items'] if i['kind'] == 'expression')
        saved = self.post(f"/api/items/{expression['id']}", {'saved': True}).json()
        self.assertTrue(saved['saved'])

        # Force the debrief to run again along the same path POST /finish uses.
        self.activate()
        with self.connect() as db:
            db.execute(
                "UPDATE conversations SET status='active', finished_at=NULL WHERE id=?", (cid,)
            )
        rerun = self.post(f'/api/conversations/{cid}/finish', {}).json()
        self.assertEqual(rerun['status'], 'done')

        items = self.get('/api/items').json()['items']
        mine = [i for i in items if i['id'] == expression['id']]
        self.assertTrue(mine, 'the saved expression disappeared after a re-debrief')
        self.assertTrue(mine[0]['saved'], 'the saved expression lost its saved flag')
        self.assertEqual(mine[0]['data']['en'], expression['data']['en'])
        saved_copies = [
            i for i in items
            if i['kind'] == 'expression' and i['conversation_id'] == cid
            and i['saved'] and i['data'].get('en') == expression['data']['en']
        ]
        self.assertEqual(len(saved_copies), 1, 'the saved expression was duplicated')

    def test_stream_failure_and_disconnect_leave_no_orphan_or_duplicate(self):
        cid = self.new_conversation()
        before = self.message_count(cid)
        real = llm.stream

        def broken(cfg, msgs, **kw):
            yield 'half '
            raise llm.LLMError('provider down')

        try:
            with mock.patch.object(llm, 'stream', broken):
                self.activate()
                events = list(conversations.prepare_stream(cid, 'Hello there.'))
        finally:
            llm.stream = real
        self.assertEqual([e['type'] for e in events], ['user', 'delta', 'error'])
        self.assertEqual(self.message_count(cid), before)

        # Saying the same line again stores exactly one user message and one reply.
        retry = self.say(cid, 'Hello there.')
        self.assertEqual(retry[-1]['type'], 'done')
        self.assertEqual(self.message_count(cid), before + 2)
        self.activate()
        with self.connect() as db:
            user_lines = [
                r['content'] for r in db.execute(
                    "SELECT content FROM messages WHERE conversation_id=? AND role='user'", (cid,)
                )
            ]
        self.assertEqual(user_lines, ['Hello there.'])

        # A browser disconnect mid-stream also rolls the half-finished turn back.
        closed = []

        def slow(cfg, msgs, **kw):
            try:
                for word in ['one ', 'two ', 'three ']:
                    yield word
            finally:
                closed.append(True)

        before = self.message_count(cid)
        try:
            with mock.patch.object(llm, 'stream', slow):
                self.activate()
                stream = conversations.prepare_stream(cid, 'Are you there?')
                self.assertEqual(next(stream)['type'], 'user')
                self.assertEqual(next(stream)['type'], 'delta')
                stream.close()
        finally:
            llm.stream = real
        self.assertEqual(closed, [True])
        self.assertEqual(self.message_count(cid), before)

    def test_concurrent_settings_saves_keep_one_consistent_value(self):
        pairs = [
            ('A2', 'paper'), ('B1', 'warm'), ('B2', 'ink'), ('C1', 'contrast'),
            ('A2', 'warm'), ('B1', 'ink'), ('B2', 'contrast'), ('C1', 'paper'),
        ]

        def save(pair):
            set_user(self.user)
            return update_config({'level': pair[0], 'theme': pair[1]})

        with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
            results = list(pool.map(save, pairs))
        self.assertEqual(len(results), len(pairs))

        self.activate()
        final = load_config()
        self.assertIn((final['level'], final['theme']), pairs)
        personal_path = core_config.USERS / str(self.user['id']) / 'settings.json'
        personal = json.loads(personal_path.read_text('utf-8'))
        self.assertEqual((personal['level'], personal['theme']),
                         (final['level'], final['theme']))
        # The shared config file must still be a complete JSON document.
        shared = json.loads(core_config.CONFIG.read_text('utf-8'))
        self.assertIn('provider', shared)
