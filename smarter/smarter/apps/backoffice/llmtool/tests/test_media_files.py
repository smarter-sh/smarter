"""Test the media files: their keys and links, saving them, and reading the images of a conversation."""

import base64
from unittest.mock import patch

from smarter.apps.backoffice.llmtool.media.calls import MadeMedia
from smarter.apps.backoffice.llmtool.media.files import (
    attached_image_urls,
    image_of_data_url,
    image_of_media_url,
    media_url,
    object_key_of,
    save_media,
)
from smarter.apps.core.infrastructure.exceptions import StorageServiceError
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.common.conf import smarter_settings
from smarter.lib.openai.messages import assistant_message, text_part, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

QUEUE = "smarter.apps.backoffice.prompt.tasks.queue.queue_save_prompt_media"
"""The queue function that saves a file's row."""


class TestMediaFiles(SmarterTestBase):
    """Test where the files are kept, and how they are read back."""

    def setUp(self):
        super().setUp()
        self.provider = InMemoryProvider()
        configure_provider(lambda: self.provider)
        self.addCleanup(configure_provider, None)

    def test_object_key_and_url(self):
        self.assertEqual(object_key_of("abc", "png"), "chat-media/abc.png")
        base_url = smarter_settings.environment_url.rstrip("/")
        self.assertEqual(media_url("abc", "mp3"), f"{base_url}/chat-media/abc.mp3")

    def test_save_media(self):
        """The file goes to the storage, its row to the worker, and its link is returned."""
        made = MadeMedia(content=b"png", content_type="image/png", extension="png")
        with patch(QUEUE) as queue:
            saved = save_media(11, "image", made)
        self.assertEqual(saved.object_key, f"chat-media/{saved.token}.png")
        self.assertTrue(saved.url.endswith(f"/chat-media/{saved.token}.png"))
        stored = self.provider.storage.objects[saved.object_key]
        self.assertEqual((stored.content, stored.content_type), (b"png", "image/png"))
        queue.assert_called_once_with(11, "image", saved.token, saved.object_key, "image/png", "png", 3)

    def test_image_of_data_url(self):
        encoded = base64.b64encode(b"webp").decode()
        image = image_of_data_url(f"data:image/webp;base64,{encoded}")
        assert image is not None
        self.assertEqual((image.content, image.content_type, image.extension), (b"webp", "image/webp", "webp"))
        self.assertIsNone(image_of_data_url("data:image/gif;base64,aGk="))
        self.assertIsNone(image_of_data_url("data:image/png;base64,not*base64"))
        self.assertIsNone(image_of_data_url("https://example.com/photo.png"))

    def test_image_of_media_url(self):
        """A made image is read from the storage, with the type of its extension."""
        for extension, content_type in (("png", "image/png"), ("jpg", "image/jpeg"), ("webp", "image/webp")):
            self.provider.storage.put_object(object_key_of("abc", extension), b"x", content_type)
            image = image_of_media_url(f"https://platform.example.com/chat-media/abc.{extension}")
            assert image is not None
            self.assertEqual((image.content, image.content_type, image.extension), (b"x", content_type, extension))
        self.assertIsNone(image_of_media_url("https://platform.example.com/chat-media/abc.mp3"))
        self.assertIsNone(image_of_media_url("https://example.com/photo.png"))
        with self.assertRaises(StorageServiceError):
            image_of_media_url("https://platform.example.com/chat-media/gone.png")

    def test_attached_image_urls(self):
        """Only a user message's image parts are attachments."""
        parts = [
            text_part("Look"),
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,aGk="}},
            {"type": "image_url", "image_url": "not a dict"},
            {"type": "image_url", "image_url": {"url": 7}},
        ]
        self.assertEqual(attached_image_urls(user_message(parts)), ["data:image/png;base64,aGk="])  # type: ignore[arg-type]
        self.assertEqual(attached_image_urls(user_message("text only")), [])
        self.assertEqual(attached_image_urls(assistant_message("an answer")), [])
