"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api`, the apis that Smarter speaks."""

from unittest.mock import MagicMock

from smarter.apps.backoffice.provider.models import ProviderApis
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    OPENAI_CHAT_COMPLETIONS,
    PROVIDER_APIS,
    ProviderApi,
    ProviderRejection,
    build_provider_api,
    provider_api_class,
    provider_api_for,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.api import (
    OpenAIChatCompletionsApi,
)
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestProviderApis(SmarterTestBase):
    """Each api is found by its name, and built for one Provider."""

    def test_every_api_that_a_provider_may_speak_has_its_translation(self):
        self.assertEqual(sorted(PROVIDER_APIS), sorted(ProviderApis.values))
        for api in PROVIDER_APIS:
            with self.subTest(api=api):
                self.assertTrue(issubclass(provider_api_class(api), ProviderApi))

    def test_the_openai_chat_completions_api(self):
        provider_api = build_provider_api(OPENAI_CHAT_COMPLETIONS, "https://api.example.com/v1/", "sk-test")
        self.assertIsInstance(provider_api, OpenAIChatCompletionsApi)
        self.assertEqual(provider_api.base_url, "https://api.example.com/v1/")
        self.assertEqual(provider_api.api_key, "sk-test")

    def test_the_api_of_a_provider(self):
        """A Provider's api is the one that its api field names, with its url and api key."""
        provider = MagicMock(api=OPENAI_CHAT_COMPLETIONS, base_url="https://api.example.com/v1/")
        provider.api_key.get_secret.return_value = "sk-test"
        provider_api = provider_api_for(provider)
        self.assertIsInstance(provider_api, OpenAIChatCompletionsApi)
        self.assertEqual(provider_api.base_url, "https://api.example.com/v1/")
        self.assertEqual(provider_api.api_key, "sk-test")
        provider.api_key = None
        self.assertIsNone(provider_api_for(provider).api_key)

    def test_an_api_that_smarter_does_not_speak(self):
        with self.assertRaisesRegex(SmarterConfigurationError, "does not speak the api 'carrier-pigeon'"):
            build_provider_api("carrier-pigeon", None, None)


class TestProviderRejection(SmarterTestBase):
    """A rejection says whether it is the request's own error, and whether a retry might fix it."""

    def test_statuses(self):
        cases = [
            (400, True, True),
            (404, False, True),
            (429, False, True),
            (500, False, False),
            (504, False, False),
        ]
        for status_code, is_bad_request, is_client_error in cases:
            with self.subTest(status_code=status_code):
                rejection = ProviderRejection(status_code=status_code, message="no")
                self.assertEqual(rejection.is_bad_request, is_bad_request)
                self.assertEqual(rejection.is_client_error, is_client_error)

    def test_what_a_rejection_names_is_optional(self):
        rejection = ProviderRejection(status_code=400, message="no")
        self.assertIsNone(rejection.parameter)
        self.assertIsNone(rejection.supported_reasoning_efforts)
        self.assertFalse(rejection.rejects_tools_at_reasoning_effort)
