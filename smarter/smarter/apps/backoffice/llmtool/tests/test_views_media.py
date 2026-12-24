"""Test the link to an image or a recording that the LLM made, ``/chat-media/<token>.<extension>``."""

import secrets
from unittest.mock import patch

from django.test import Client

from smarter.apps.backoffice.prompt.models import Prompt, PromptMedia
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.shortcuts import reverse

QUEUE_DELETE = "smarter.apps.backoffice.prompt.tasks.queue.queue_delete_prompt_media_object"
"""The queue function that the receiver of a deleted row calls."""


class TestPromptMediaView(TestAccountMixin):
    """A link redirects to its file, privately, for as long as its row exists."""

    llmclient: LLMClient
    prompt: Prompt
    media: PromptMedia

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name=f"test_media_view_{cls.hash_suffix}", user_profile=cls.user_profile
        )
        cls.prompt = Prompt.objects.create(
            session_key=f"test_media_view_{secrets.token_urlsafe(16)}",
            llmclient=cls.llmclient,
            user_profile=cls.user_profile,
            url="https://localhost:9357/test-media-view",
            ip_address="192.1.1.1",
            user_agent="unittest",
        )
        cls.media = PromptMedia.objects.create(
            prompt=cls.prompt,
            kind=PromptMedia.Kinds.IMAGE,
            object_key="chat-media/test.png",
            content_type="image/png",
            extension="png",
            size=1,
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

    def url(self, token: str, extension: str) -> str:
        return reverse("prompt_media_view", kwargs={"token": token, "extension": extension})

    def test_the_url(self):
        self.assertEqual(self.url("abc", "png"), "/chat-media/abc.png")

    def test_redirects_to_the_file(self):
        """Anybody with the link is redirected, inline, and the url is neither cached nor referred."""
        response = Client().get(self.url(self.media.token, "png"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("chat-media/test.png", response["Location"])
        self.assertNotIn("filename", response["Location"])
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")

    def test_unknown_links(self):
        """A token that names no file, or the wrong extension, is not found."""
        client = Client()
        self.assertEqual(client.get(self.url("unknown", "png")).status_code, 404)
        self.assertEqual(client.get(self.url(self.media.token, "mp3")).status_code, 404)

    def test_the_storage_fails(self):
        self.provider.storage.fail = "the storage is down"
        response = Client().get(self.url(self.media.token, "png"))
        self.assertEqual(response.status_code, 502)
