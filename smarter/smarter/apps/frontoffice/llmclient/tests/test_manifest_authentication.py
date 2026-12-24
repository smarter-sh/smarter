"""Test the LLMClient manifest's spec.config.authentication."""

from pydantic import ValidationError

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.authentication import (
    SAMLLMClientSpecConfigAuthentication,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

ISSUER = "https://login.example.com/"


class TestLLMClientAuthentication(SmarterTestBase):
    """Test the settings that go together."""

    def test_valid(self):
        for settings in (
            {},
            {"mode": "anonymous"},
            {"mode": "optional", "secret": "signing_secret"},
            {"mode": "required", "secret": "signing_secret", "audience": "my-application"},
            {"mode": "required", "issuer": ISSUER, "audience": "my-application"},
        ):
            with self.subTest(settings=settings):
                SAMLLMClientSpecConfigAuthentication.model_validate(settings)

    def test_the_default_is_anonymous(self):
        self.assertEqual(SAMLLMClientSpecConfigAuthentication().mode, "anonymous")

    def test_an_empty_issuer_is_none(self):
        authentication = SAMLLMClientSpecConfigAuthentication(mode="optional", secret="signing_secret", issuer="")
        self.assertIsNone(authentication.issuer)

    def test_invalid(self):
        for settings, error in (
            ({"mode": "sometimes"}, "mode"),
            ({"mode": "optional"}, "requires a secret or an issuer"),
            ({"mode": "required"}, "requires a secret or an issuer"),
            ({"mode": "required", "issuer": ISSUER}, "audience is required"),
            ({"secret": "signing_secret", "issuer": ISSUER, "audience": "a"}, "not both"),
            ({"issuer": "http://login.example.com/", "audience": "a"}, "not an https url"),
            ({"issuer": "login.example.com", "audience": "a"}, "not an https url"),
            ({"issuer": f"{ISSUER}?tenant=1", "audience": "a"}, "not an https url"),
        ):
            with self.subTest(settings=settings):
                with self.assertRaisesRegex(ValidationError, error):
                    SAMLLMClientSpecConfigAuthentication.model_validate(settings)
