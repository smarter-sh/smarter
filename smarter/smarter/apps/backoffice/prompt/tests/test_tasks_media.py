"""
Test :mod:`smarter.apps.backoffice.prompt.tasks.media`, the tasks that record a media file, and delete it with its row.

The tasks are called directly, which runs them synchronously, in this process, against an in-memory storage.
"""

import secrets
from unittest.mock import patch

from smarter.apps.backoffice.prompt.models import Prompt, PromptMedia
from smarter.apps.backoffice.prompt.tasks.media import (
    delete_prompt_media_object,
    save_prompt_media,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.frontoffice.llmclient.models import LLMClient

QUEUE_DELETE = "smarter.apps.backoffice.prompt.tasks.queue.queue_delete_prompt_media_object"
"""The queue function that the receiver of a deleted row calls."""


class TestPromptMediaTasks(TestAccountMixin):
    """A file's row is saved once, and deleting the row deletes the file."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_media_tasks_{cls.hash_suffix}", user_profile=cls.user_profile
        )
        cls.prompt = Prompt.objects.create(
            session_key=f"test_media_tasks_{secrets.token_urlsafe(16)}",
            llmclient=cls.llmclient,
            user_profile=cls.user_profile,
            url="https://localhost:9357/test-media-tasks",
            ip_address="192.1.1.1",
            user_agent="unittest",
        )

    @classmethod
    def tearDownClass(cls):
        with patch(QUEUE_DELETE):
            cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.provider = InMemoryProvider()
        configure_provider(lambda: self.provider)
        self.addCleanup(configure_provider, None)

    def save(self, token: str) -> None:
        save_prompt_media(self.prompt.pk, "image", token, f"chat-media/{token}.png", "image/png", "png", 3)

    def test_save_prompt_media_is_idempotent(self):
        token = secrets.token_urlsafe(16)
        self.save(token)
        self.save(token)
        rows = PromptMedia.objects.filter(token=token)
        self.assertEqual(rows.count(), 1)
        media = rows.get()
        self.assertEqual((media.kind, media.object_key, media.size), ("image", f"chat-media/{token}.png", 3))
        self.assertIn("image", str(media))
        with patch(QUEUE_DELETE):
            media.delete()

    def test_deleting_a_row_queues_its_file(self):
        token = secrets.token_urlsafe(16)
        self.save(token)
        with patch(QUEUE_DELETE) as queue:
            PromptMedia.objects.filter(token=token).delete()
        queue.assert_called_once_with(f"chat-media/{token}.png")

    def test_delete_prompt_media_object(self):
        """The file goes; deleting one that is gone is not an error."""
        self.provider.storage.put_object("chat-media/abc.png", b"x", "image/png")
        delete_prompt_media_object("chat-media/abc.png")
        self.assertNotIn("chat-media/abc.png", self.provider.storage.objects)
        delete_prompt_media_object("chat-media/abc.png")
