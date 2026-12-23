"""Test the LLMClient manifest's spec.config.profile."""

from pydantic import ValidationError

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config import (
    SAMLLMClientSpecConfig,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.profile import (
    DEFAULT_RETENTION_DAYS,
    MAXIMUM_RETENTION_DAYS,
    SAMLLMClientSpecConfigProfile,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestLLMClientProfile(SmarterTestBase):
    """Test the settings of the visitors' profiles."""

    def test_off_by_default(self):
        profile = SAMLLMClientSpecConfigProfile()
        self.assertFalse(profile.enabled)
        self.assertEqual(profile.retentionDays, DEFAULT_RETENTION_DAYS)
        self.assertEqual(profile.rankedTools, [])

    def test_retention_days_are_bounded(self):
        for days in (0, MAXIMUM_RETENTION_DAYS + 1):
            with self.subTest(days=days):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigProfile(retentionDays=days)

    def test_ranked_tools_are_each_named_once(self):
        profile = SAMLLMClientSpecConfigProfile(rankedTools=[" generate_image ", "", "generate_image", "draw"])
        self.assertEqual(profile.rankedTools, ["generate_image", "draw"])

    def test_a_profile_needs_feedback(self):
        """A profile is learned from likes and dislikes, which only feedback buttons or swipe collect."""
        prompt = {"provider": "openai"}
        with self.assertRaisesRegex(ValidationError, "feedback"):
            SAMLLMClientSpecConfig.model_validate({"prompt": prompt, "profile": {"enabled": True}})
        with self.assertRaisesRegex(ValidationError, "feedback"):
            SAMLLMClientSpecConfig.model_validate(
                {"prompt": prompt, "profile": {"enabled": True}, "feedback": {"buttons": False}}
            )
        for feedback in ({"buttons": True}, {"swipe": True}):
            with self.subTest(feedback=feedback):
                config = SAMLLMClientSpecConfig.model_validate(
                    {"prompt": prompt, "profile": {"enabled": True}, "feedback": feedback}
                )
                self.assertTrue(config.config_profile_enabled())

    def test_a_disabled_profile_needs_nothing(self):
        config = SAMLLMClientSpecConfig.model_validate({"prompt": {"provider": "openai"}, "profile": {}})
        self.assertFalse(config.config_profile_enabled())
        config = SAMLLMClientSpecConfig.model_validate({"prompt": {"provider": "openai"}})
        self.assertFalse(config.config_profile_enabled())
