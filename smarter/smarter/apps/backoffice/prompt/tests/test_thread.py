"""Test smarter.apps.backoffice.prompt.thread: a chat session's thread, saved one message at a time."""

import secrets
from datetime import datetime, timezone
from typing import cast
from unittest.mock import patch

from cache_results import lazy_cache
from smarter_types.messages import SmarterThreadMessage

from smarter.apps.backoffice.prompt.models import Prompt, PromptMessage
from smarter.apps.backoffice.prompt.thread import (
    cached_thread,
    length_cache_key,
    load_thread,
    message_cache_key,
    role_of_stored,
    save_changes,
    save_message,
    stored_message,
)
from smarter.apps.backoffice.provider.services.text_completion.lib import (
    thread as harness_thread,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import marked
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message, user_message

from .base_classes import TestPromptQueuedTasksMixin
from .thread_rows import store_thread

SENT_AT = datetime(2026, 12, 24, 20, 1, tzinfo=timezone.utc)
"""When the harness adds every message of these tests."""


def new_message(text: str) -> SmarterThreadMessage:
    """A user message, marked as added by the current prompt, as the harness appends it."""
    with patch.object(harness_thread.timezone, "now", return_value=SENT_AT):
        message = marked(user_message(text), True)
    return message


def saved_message(text: str) -> dict[str, object]:
    """The same message, as it is saved: with the time at which it was added."""
    return {**user_message(text), OpenAIMessageKeys.SMARTER_SENT_AT_KEY: SENT_AT.isoformat()}


class TestThread(TestAccountMixin, TestPromptQueuedTasksMixin):
    """Test saving and reading a thread: Redis for the next prompt, PromptMessage rows for later."""

    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(name=f"test_thread_{cls.hash_suffix}", user_profile=cls.user_profile)

    @classmethod
    def tearDownClass(cls):
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=self.user_profile,
            llmclient=self.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.example.com",
        )
        self.addCleanup(self.prompt.delete)
        self.save_task = self.prompt_tasks["save_prompt_message"]

    def run_on_commit_now(self):
        """Run the queue module's on_commit functions at once, as they are outside a transaction."""
        patcher = patch(
            "smarter.apps.backoffice.prompt.tasks.queue.transaction.on_commit", side_effect=lambda func: func()
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_stored_message_drops_the_new_mark(self):
        message = new_message("hi")
        stored = stored_message(message)
        self.assertNotIn(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, stored)
        self.assertIn(OpenAIMessageKeys.SMARTER_IS_NEW_KEY, message)

    def test_role_of_stored(self):
        self.assertEqual(role_of_stored(user_message("hi")), OpenAIMessageKeys.USER_MESSAGE_KEY)
        # a message without a role, which no helper builds.
        no_role = cast(SmarterThreadMessage, {OpenAIMessageKeys.MESSAGE_CONTENT_KEY: "no role"})
        self.assertEqual(role_of_stored(no_role), "")

    def test_a_new_session_has_no_thread(self):
        self.assertEqual(load_thread(self.prompt.pk), [])
        self.assertIsNone(lazy_cache.get(length_cache_key(self.prompt.pk)))

    def test_save_message_writes_redis_and_queues_the_row(self):
        """The next prompt reads the message from Redis at once; smarter-worker inserts its row."""
        self.run_on_commit_now()
        save_message(self.prompt.pk, 0, new_message("hi"))
        self.assertEqual(load_thread(self.prompt.pk), [saved_message("hi")])
        self.save_task.delay.assert_called_once_with(self.prompt.pk, 0, saved_message("hi"))
        self.assertFalse(PromptMessage.objects.filter(prompt=self.prompt).exists())

    def test_save_message_raises_the_length_only(self):
        """A message saved again at an earlier sequence leaves the thread's length as it is."""
        self.run_on_commit_now()
        save_message(self.prompt.pk, 0, new_message("first"))
        save_message(self.prompt.pk, 1, new_message("second"))
        save_message(self.prompt.pk, 0, new_message("first, redacted"))
        self.assertEqual(lazy_cache.get(length_cache_key(self.prompt.pk)), 2)
        thread = load_thread(self.prompt.pk)
        self.assertEqual(thread, [saved_message("first, redacted"), saved_message("second")])

    def test_the_thread_is_read_from_its_rows_without_redis(self):
        """Without the Redis copy, the thread comes from its rows, in order, and is written to Redis again."""
        messages: list[SmarterThreadMessage] = [user_message("one"), assistant_message("two"), user_message("three")]
        store_thread(self.prompt, messages)
        self.assertIsNone(cached_thread(self.prompt.pk))
        self.assertEqual(load_thread(self.prompt.pk), [dict(message) for message in messages])
        self.assertEqual(cached_thread(self.prompt.pk), [dict(message) for message in messages])

    def test_a_lost_message_reads_the_rows(self):
        """When Redis has lost one message of the thread, the whole thread is read from its rows."""
        messages: list[SmarterThreadMessage] = [user_message("one"), assistant_message("two")]
        store_thread(self.prompt, messages)
        load_thread(self.prompt.pk)
        lazy_cache.delete(message_cache_key(self.prompt.pk, 1))
        self.assertIsNone(cached_thread(self.prompt.pk))
        self.assertEqual(load_thread(self.prompt.pk), [dict(message) for message in messages])

    def test_save_changes_saves_new_and_changed_messages_only(self):
        """Each step saves the message it added, and any earlier message that it changed."""
        self.run_on_commit_now()
        thread: list[SmarterThreadMessage] = [new_message("one")]
        saved = save_changes(self.prompt.pk, [], thread)
        self.assertEqual(self.save_task.delay.call_count, 1)

        thread.append(new_message("two"))
        saved = save_changes(self.prompt.pk, saved, thread)
        self.assertEqual(self.save_task.delay.call_count, 2)
        self.save_task.delay.assert_called_with(self.prompt.pk, 1, saved_message("two"))

        # the marks change from turn to turn, and aren't saved, so a message whose mark changed isn't saved again.
        thread[0] = marked(thread[0], False)
        saved = save_changes(self.prompt.pk, saved, thread)
        self.assertEqual(self.save_task.delay.call_count, 2)

        thread[0] = new_message("one, redacted")
        save_changes(self.prompt.pk, saved, thread)
        self.assertEqual(self.save_task.delay.call_count, 3)
        self.save_task.delay.assert_called_with(self.prompt.pk, 0, saved_message("one, redacted"))

    def test_save_changes_logs_a_shorter_thread(self):
        saved: list[SmarterThreadMessage] = [user_message("one"), user_message("two")]
        with patch("smarter.apps.backoffice.prompt.thread.logger") as logger:
            save_changes(self.prompt.pk, saved, [user_message("one")])
        logger.warning.assert_called_once()
