"""Test the lookup of the Provider that makes an LLMClient's media, and its client."""

from unittest.mock import MagicMock, patch

import openai

from smarter.apps.backoffice.llmtool.media.providers import (
    MEDIA_MAX_RETRIES,
    MEDIA_TIMEOUT_SECONDS,
    media_client,
    media_provider,
    speaks_openai,
)
from smarter.apps.backoffice.provider.models import Provider, ProviderApis
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.exceptions import SmarterConfigurationError

PROVIDER_API_FOR = "smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.provider_api_for"
"""The function that builds a Provider's api, which :func:`media_client` imports when it is called."""


class TestMediaProviders(TestAccountMixin):
    """Test which Providers make media, and how they are called."""

    def test_media_provider(self):
        """The owner's readable, active Provider is found by its name; anything else is None."""
        provider = media_provider("openai", self.admin_user)
        assert provider is not None
        self.assertEqual(provider.name, "openai")
        self.assertIsNone(media_provider("no_such_provider", self.admin_user))
        self.assertIsNone(media_provider(None, self.admin_user))
        self.assertIsNone(media_provider("openai", None))

    def test_speaks_openai(self):
        provider = Provider(name="x", api=ProviderApis.OPENAI_CHAT_COMPLETIONS.value)
        self.assertTrue(speaks_openai(provider))
        provider.api = "anthropic-messages"
        self.assertFalse(speaks_openai(provider))

    def test_media_client(self):
        """A Provider of OpenAI's api has an OpenAI client, with the media timeout; any other is refused."""
        provider = Provider.objects.get(name="openai")
        client = media_client(provider)
        self.assertIsInstance(client, openai.OpenAI)
        self.assertEqual(client.timeout, MEDIA_TIMEOUT_SECONDS)
        self.assertEqual(client.max_retries, MEDIA_MAX_RETRIES)
        with patch(PROVIDER_API_FOR, return_value=MagicMock()):
            with self.assertRaises(SmarterConfigurationError):
                media_client(provider)
