"""Test :mod:`smarter.apps.backoffice.prompt.turns`: whose turn it is in a chat session."""

import random
from unittest.mock import patch

from smarter.apps.backoffice.prompt import turns
from smarter.lib.openai.messages import assistant_message, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestTurns(SmarterTestBase):
    """A session's prompts take turns with those that the platform sends."""

    def setUp(self):
        """Give each test a session of its own: the count of the platform's prompts stays in Redis for a day."""
        super().setUp()
        self.session_id = random.randint(10**9, 10**10)

    def test_a_persons_prompt(self):
        with turns.answering(self.session_id):
            self.assertTrue(turns.is_answering(self.session_id))
            self.assertFalse(turns.is_answering_platform(self.session_id))
            self.assertEqual(turns.current_source(), "")
        self.assertFalse(turns.is_answering(self.session_id))
        self.assertEqual(turns.platform_turns(self.session_id), 0)

    def test_the_platforms_prompt(self):
        """It names its source and is counted, even if it fails."""
        with self.assertRaises(ValueError):
            with turns.answering(self.session_id, "team"):
                self.assertTrue(turns.is_answering_platform(self.session_id))
                self.assertEqual(turns.current_source(), "team")
                raise ValueError()
        self.assertFalse(turns.is_answering_platform(self.session_id))
        self.assertEqual(turns.platform_turns(self.session_id), 1)

    def test_a_person_waits_for_the_platform(self):
        with turns.answering(self.session_id, "team"):
            with patch.object(turns, "MAXIMUM_WAIT_SECONDS", 0.05), patch.object(turns, "POLL_SECONDS", 0.01):
                with patch.object(turns.time, "sleep") as sleep:
                    with turns.answering(self.session_id):
                        sleep.assert_called()
            # the person's turn ended without ending the platform's.
            self.assertTrue(turns.is_answering_platform(self.session_id))

    def test_who_wrote_a_message(self):
        self.assertFalse(turns.is_from_platform(dict(user_message("Hi"))))
        self.assertTrue(turns.is_from_platform({**user_message("Hi"), "smarter_source": "team"}))
        self.assertFalse(turns.is_from_platform({**assistant_message("Hi"), "smarter_source": "team"}))
