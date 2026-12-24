"""Test the manifest's ``spec.config.media``: its defaults, and the settings that it refuses."""

from pydantic import ValidationError

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_MAXIMUM_PER_CONVERSATION,
    DEFAULT_SPEECH_MODEL,
    DEFAULT_TRANSCRIPTION_MODEL,
    DEFAULT_VOICE,
    MAXIMUM_MAXIMUM_PER_CONVERSATION,
    SAMLLMClientSpecConfigMedia,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestManifestMedia(SmarterTestBase):
    """Test the media settings of an LLMClient's manifest."""

    def test_defaults(self):
        """Each block needs no setting of its own: the models, size, quality and voice have defaults."""
        media = SAMLLMClientSpecConfigMedia.model_validate({"images": {}, "speech": {}, "transcription": {}})
        assert media.images is not None and media.speech is not None and media.transcription is not None
        self.assertEqual(
            (media.images.model, media.images.size, media.images.quality), (DEFAULT_IMAGE_MODEL, "1024x1024", "low")
        )
        self.assertIsNone(media.images.provider)
        self.assertEqual((media.speech.model, media.speech.voice), (DEFAULT_SPEECH_MODEL, DEFAULT_VOICE))
        self.assertEqual(media.transcription.model, DEFAULT_TRANSCRIPTION_MODEL)
        self.assertEqual(media.maxPerConversation, DEFAULT_MAXIMUM_PER_CONVERSATION)

    def test_needs_something_to_make(self):
        with self.assertRaises(ValidationError) as context:
            SAMLLMClientSpecConfigMedia.model_validate({"maxPerConversation": 2})
        self.assertIn("at least one of images, speech, transcription and attachments", str(context.exception))

    def test_refused_settings(self):
        for media in (
            {"images": {"size": "256x256"}},
            {"images": {"quality": "hd"}},
            {"images": {"model": ""}},
            {"speech": {}, "maxPerConversation": MAXIMUM_MAXIMUM_PER_CONVERSATION + 1},
            {"speech": {}, "maxPerConversation": 0},
        ):
            with self.subTest(media=media):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigMedia.model_validate(media)
