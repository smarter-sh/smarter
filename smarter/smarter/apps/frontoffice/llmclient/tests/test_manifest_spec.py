"""Test the LLMClient manifest's spec.config: its prompt and styles, prompt.allowedOrigins, and the system role."""

from unittest.mock import patch

from pydantic import ValidationError

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config import (
    SAMLLMClientSpecConfig,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.prompt import (
    SAMLLMClientSpecConfigPrompt,
)
from smarter.lib.manifest import system_role
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestLLMClientSpecConfigAllowedOrigins(SmarterTestBase):
    """Test the validation and normalization of spec.config.prompt.allowedOrigins."""

    def test_default_is_empty(self):
        self.assertEqual(SAMLLMClientSpecConfigPrompt().allowedOrigins, [])

    def test_origins_are_normalized(self):
        config = SAMLLMClientSpecConfigPrompt(
            allowedOrigins=["HTTPS://WWW.Example.com/", "http://localhost:5173", "https://www.example.com"]
        )
        self.assertEqual(config.allowedOrigins, ["https://www.example.com", "http://localhost:5173"])

    def test_none_is_empty(self):
        self.assertEqual(SAMLLMClientSpecConfigPrompt(allowedOrigins=None).allowedOrigins, [])

    def test_invalid_origins(self):
        for origin in (
            "*",
            "https://*.example.com",
            "www.example.com",
            "ftp://example.com",
            "https://www.example.com/path",
            "https://www.example.com?x=1",
            "https://-bad.example.com",
        ):
            with self.subTest(origin=origin):
                with self.assertRaises(ValidationError):
                    SAMLLMClientSpecConfigPrompt(allowedOrigins=[origin])


class TestLLMClientSpecConfig(SmarterTestBase):
    """Test spec.config, which is split into prompt and styles."""

    def test_prompt_is_required(self):
        with self.assertRaises(ValidationError):
            # the test checks that a missing prompt is refused.
            SAMLLMClientSpecConfig()  # type: ignore[call-arg]

    def test_styles_are_optional(self):
        config = SAMLLMClientSpecConfig(prompt={"appName": "Example"})
        self.assertEqual(config.prompt.appName, "Example")
        self.assertIsNone(config.styles)

    def test_prompt_and_styles(self):
        config = SAMLLMClientSpecConfig(
            prompt={"appName": "Example"},
            styles={"appLogoUrl": "https://cdn.example.com/logo.png", "messageList": {"backgroundColor": "#fff"}},
        )
        assert config.styles is not None
        self.assertEqual(config.styles.appLogoUrl, "https://cdn.example.com/logo.png")
        assert config.styles.messageList is not None
        self.assertEqual(config.styles.messageList.backgroundColor, "#fff")

    def test_settings_outside_of_prompt_are_ignored(self):
        """The model ignores keys that it doesn't define. Apply rejects them, see the broker's tests."""
        with self.assertRaises(ValidationError):
            # the test checks that a setting outside of prompt is refused.
            SAMLLMClientSpecConfig(appName="Example")  # type: ignore[call-arg]


class TestLLMClientSpecConfigStaffOnly(SmarterTestBase):
    """Test spec.config.prompt.staffOnly."""

    def test_default_is_false(self):
        self.assertFalse(SAMLLMClientSpecConfigPrompt().staffOnly)

    def test_true(self):
        self.assertTrue(SAMLLMClientSpecConfigPrompt(staffOnly=True).staffOnly)


class TestLLMClientSpecConfigPromptSystemRole(SmarterTestBase):
    """A default system role may be long, is logged when it is unusually long, and is rejected only when absurdly long."""

    def test_default_system_role(self):
        longest = "a" * system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH
        too_long = "a" * (system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH + 1)
        with patch.object(system_role, "logger") as logger:
            self.assertIsNone(
                SAMLLMClientSpecConfigPrompt.model_validate({"defaultSystemRole": None}).defaultSystemRole
            )
            self.assertEqual(
                SAMLLMClientSpecConfigPrompt.model_validate({"defaultSystemRole": longest}).defaultSystemRole, longest
            )
        logger.warning.assert_called_once()
        with self.assertRaises(ValidationError):
            SAMLLMClientSpecConfigPrompt.model_validate({"defaultSystemRole": too_long})

    def test_schema_publishes_the_maximum(self):
        schema = SAMLLMClientSpecConfigPrompt.model_json_schema()["properties"]["defaultSystemRole"]
        lengths = [schema.get("maxLength")] + [branch.get("maxLength") for branch in schema.get("anyOf", [])]
        self.assertIn(system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH, lengths)
