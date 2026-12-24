"""Test the LLMClient manifest's spec.config.feedback."""

from pydantic import ValidationError

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.feedback import (
    SAMLLMClientSpecConfigFeedback,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestLLMClientFeedback(SmarterTestBase):
    """Test how the chat asks for feedback."""

    def test_off_by_default(self):
        feedback = SAMLLMClientSpecConfigFeedback()
        self.assertFalse(feedback.buttons)
        self.assertFalse(feedback.swipe)

    def test_invalid(self):
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigFeedback.model_validate({"buttons": "often"})
