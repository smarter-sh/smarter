"""
Test the initialize_providers management command,.

:mod:`smarter.apps.backoffice.provider.management.commands.initialize_providers`.

The command creates and updates the platform's built-in Providers, which these tests must not
change, so they run its methods for a test account, with a test provider name, and with the
provider's models api mocked.
"""

import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from smarter.apps.backoffice.provider.const import (
    BUILTIN_PROVIDER_API_KEY_SECRET_NAMES,
    GOOGLE_MAPS_API_KEY_SECRET_NAME,
    GOOGLE_SERVICE_ACCOUNT_SECRET_NAME,
)
from smarter.apps.backoffice.provider.management.commands import initialize_providers
from smarter.apps.backoffice.provider.models import (
    Provider,
    ProviderModel,
    ProviderStatus,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.lib import json

from .base_classes import (
    TestProviderQueuedTasksMixin,
)

SECRET_NAME = "test_initialize_providers_api_key"
"""The test Provider's API key Secret, which every key's only source is (issue #1099)."""
LOGO = "logo.svg"


def models_response(status_code=200, data=None) -> MagicMock:
    response = MagicMock(status_code=status_code, text="error text")
    response.json.return_value = {"data": data if data is not None else [{"id": "model-a"}, {"id": "model-b"}, {}]}
    return response


class TestInitializeProviders(TestAccountMixin, TestProviderQueuedTasksMixin):
    """Test initialize_generic_provider(), each provider's configuration, and handle()."""

    def setUp(self):
        super().setUp()
        self.name = f"test_init_provider_{self.hash_suffix}"
        self.addCleanup(Provider.objects.filter(name=self.name).delete)
        self.secret = self.admin_secret(SECRET_NAME, "sk-test-initialize")
        self.command = initialize_providers.Command(stdout=StringIO(), stderr=StringIO())
        self.command.user_profile = self.user_profile
        self.command.missing_api_keys = []

        # the provider's logo, which the command reads from its data/logos/<name>/ folder.
        tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "data" / "logos" / self.name).mkdir(parents=True)
        (Path(tmp.name) / "data" / "logos" / self.name / LOGO).write_text("<svg/>")
        # creating a ProviderModel queues verify_provider_model, which TestProviderQueuedTasksMixin records, so that
        # no worker writes ProviderModelVerifications while the cleanup deletes the provider.
        patcher = patch.object(initialize_providers, "HERE", Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def admin_secret(self, name: str, value: str) -> Secret:
        """Create one of the test admin's Secrets, deleted when the test ends."""
        secret = Secret.objects.create(name=name, user_profile=self.user_profile, encrypted_value=Secret.encrypt(value))
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def initialize(self, api_key_secret_name: str = SECRET_NAME):
        self.command.initialize_generic_provider(
            api_key_secret_name=api_key_secret_name,
            name=self.name,
            provider_configuration={
                "description": "a test provider",
                "base_url": "https://api.example.com/v1/",
                "default_model": "model-b",
            },
            logo_filename=LOGO,
            provider_api_url="https://example.com/keys",
        )

    def test_initialize_generic_provider(self):
        """Test that the provider, its api key secret, its logo and its models are created."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()) as get:
            self.initialize()
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer sk-test-initialize"})
        provider = Provider.objects.get(name=self.name)
        self.assertTrue(provider.is_active)
        assert provider.api_key is not None
        self.assertEqual(provider.api_key.get_secret(), "sk-test-initialize")
        assert provider.logo.name is not None
        self.assertTrue(provider.logo.name.endswith(".svg"))
        models = ProviderModel.objects.filter(provider=provider)
        self.assertEqual(sorted(models.values_list("name", flat=True)), ["model-a", "model-b"])
        self.assertTrue(models.get(name="model-b").is_default)
        self.addCleanup(provider.logo.delete, save=False)

    def test_provider_keeps_its_verification_when_initialized_again(self):
        """Test that a new provider is created verified and active, and that initializing again, as each deploy does, leaves a provider that failed verification, or that an admin suspended, disabled."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        self.assertEqual(provider.status, ProviderStatus.VERIFIED)
        self.assertTrue(provider.is_active)
        self.assertTrue(provider.is_verified)

        # the provider failed verification, and an admin suspended it.
        Provider.objects.filter(pk=provider.pk).update(
            status=ProviderStatus.FAILED, is_active=False, is_verified=False, is_suspended=True, description="stale"
        )
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        provider.refresh_from_db()
        self.assertEqual(provider.status, ProviderStatus.FAILED)
        self.assertFalse(provider.is_active)
        self.assertFalse(provider.is_verified)
        self.assertTrue(provider.is_suspended)
        self.assertEqual(provider.description, "a test provider")

    def test_unchanged_provider_is_not_saved_again(self):
        """Test that initializing again, as each deploy does, saves neither an unchanged provider, nor its logo, nor its models."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        logo_name = provider.logo.name
        updated_at = provider.updated_at
        with (
            patch.object(initialize_providers.requests, "get", return_value=models_response()),
            patch.object(ProviderModel, "save", autospec=True) as save_model,
        ):
            self.initialize()
        provider.refresh_from_db()
        self.assertEqual(provider.updated_at, updated_at)
        self.assertEqual(provider.logo.name, logo_name)
        save_model.assert_not_called()

    def test_has_logo(self):
        """Test that has_logo() compares the stored logo's content, and is False without a readable logo."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        self.assertTrue(initialize_providers.Command.has_logo(provider, b"<svg/>"))
        self.assertFalse(initialize_providers.Command.has_logo(provider, b"<svg>other</svg>"))
        with patch.object(type(provider.logo), "open", side_effect=FileNotFoundError("gone")):
            self.assertFalse(initialize_providers.Command.has_logo(provider, b"<svg/>"))
        self.assertFalse(initialize_providers.Command.has_logo(MagicMock(logo=None), b"<svg/>"))

    def test_models_keep_is_active_when_initialized_again(self):
        """Test that new models are created active, and that initializing again, as each deploy does, leaves an existing model's is_active, which its verification set, as it was."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        models = ProviderModel.objects.filter(provider=provider)
        self.assertTrue(all(models.values_list("is_active", flat=True)))

        # the models failed verification.
        models.update(is_active=False, description="stale")
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        self.assertFalse(any(models.values_list("is_active", flat=True)))
        self.assertEqual(models.get(name="model-a").description, f"model-a model for {provider.name}.")

        # without an api key, only the default model is initialized, and it too keeps its is_active.
        with patch.object(initialize_providers.requests, "get") as get:
            self.initialize(api_key_secret_name="test_initialize_providers_no_such_secret")
            get.assert_not_called()
        self.assertFalse(models.get(name="model-b").is_active)

    def test_provider_auth_headers(self):
        """Test the headers with which each provider authenticates to its models api."""
        self.assertEqual(
            initialize_providers.anthropic_auth_headers("k"),
            {"x-api-key": "k", "anthropic-version": initialize_providers.ANTHROPIC_VERSION},
        )
        self.assertEqual(initialize_providers.googleai_auth_headers("k"), {"x-goog-api-key": "k"})
        self.assertEqual(initialize_providers.bearer_auth_headers("k"), {"Authorization": "Bearer k"})

    def test_anthropic_and_googleai_models_requests(self):
        """Test that Anthropic and Google AI send their own auth headers and a page size, rather than a Bearer token."""
        for method, header, params in (
            ("initialize_anthropic", "x-api-key", {"limit": "1000"}),
            ("initialize_googleai", "x-goog-api-key", {"pageSize": "1000"}),
        ):
            with (
                self.subTest(method=method),
                patch.object(initialize_providers.Command, "initialize_generic_provider") as generic,
            ):
                getattr(self.command, method)()
                kwargs = generic.call_args.kwargs
                self.assertIn(header, kwargs["auth_headers"]("k"))
                self.assertEqual(kwargs["models_params"], params)

    def test_custom_auth_headers_and_params(self):
        """Test that a provider's auth headers and query parameters are sent to its models api."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()) as get:
            self.command.initialize_generic_provider(
                api_key_secret_name=SECRET_NAME,
                name=self.name,
                provider_configuration={
                    "description": "a test provider",
                    "base_url": "https://api.example.com/v1/",
                    "default_model": "model-b",
                },
                logo_filename=LOGO,
                provider_api_url="https://example.com/keys",
                auth_headers=initialize_providers.anthropic_auth_headers,
                models_params={"limit": "1000"},
            )
        self.addCleanup(Provider.objects.get(name=self.name).logo.delete, save=False)
        self.assertEqual(get.call_args.kwargs["headers"]["x-api-key"], "sk-test-initialize")
        self.assertEqual(get.call_args.kwargs["params"], {"limit": "1000"})

    def test_gemini_models_response(self):
        """Test that the Gemini api's chat models, listed in models with a models/ prefixed name, are created, and its other models are not."""
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "models": [
                {"name": "models/gemini-a", "supportedGenerationMethods": ["generateContent", "countTokens"]},
                {"name": "models/model-b"},
                {},
                {"name": "models/gemini-embedding", "supportedGenerationMethods": ["embedContent", "countTokens"]},
                {"name": "models/gemini-live", "supportedGenerationMethods": ["bidiGenerateContent"]},
                {"name": "models/veo", "supportedGenerationMethods": ["predictLongRunning"]},
            ]
        }
        with patch.object(initialize_providers.requests, "get", return_value=response):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        models = ProviderModel.objects.filter(provider=provider)
        self.assertEqual(sorted(models.values_list("name", flat=True)), ["gemini-a", "model-b"])
        self.assertTrue(models.get(name="model-b").is_default)
        # the count is of the models that were saved, not of all that the api listed.
        self.assertIn("initialized 2 of the 6 provider models successfully", self.command.stdout.getvalue())

    def test_context_windows_of_the_models_api(self):
        """A model's context window is saved from whichever field its provider's models api names it with."""
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "data": [
                {"id": "model-a", "context_window": 128_000},
                {"id": "model-b", "max_input_tokens": 200_000},
                {"id": "model-c", "inputTokenLimit": True},
                {"id": "model-d"},
            ]
        }
        with patch.object(initialize_providers.requests, "get", return_value=response):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        windows = dict(ProviderModel.objects.filter(provider=provider).values_list("name", "context_window"))
        self.assertEqual(windows, {"model-a": 128_000, "model-b": 200_000, "model-c": None, "model-d": None})

    def test_a_learned_context_window_is_kept(self):
        """A model whose api names no window keeps the one that Smarter learned."""
        response = MagicMock(status_code=200)
        response.json.return_value = {"data": [{"id": "model-b"}]}
        with patch.object(initialize_providers.requests, "get", return_value=response):
            self.initialize()
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        ProviderModel.objects.filter(provider=provider, name="model-b").update(context_window=64_000)
        with patch.object(initialize_providers.requests, "get", return_value=response):
            self.initialize()
        self.assertEqual(ProviderModel.objects.get(provider=provider, name="model-b").context_window, 64_000)

    def test_initialize_generic_provider_without_api_key(self):
        """
        Test that a provider whose API key Secret doesn't exist, or is empty or a placeholder, is created without a key.

        The built-in LLMClients that use it must be applied, so it is created, with its default
        model, and the missing Secret is recorded for the summary that handle() logs.
        """
        for value in (None, "SET-ME-PLEASE", "SET-ME-IN-helm/charts/smarter/values.yaml"):
            with self.subTest(value=value), patch.object(initialize_providers.requests, "get") as get:
                Secret.objects.filter(pk=self.secret.pk).delete()
                if value:
                    self.secret = self.admin_secret(SECRET_NAME, value)
                self.command.missing_api_keys = []
                self.initialize()
                get.assert_not_called()
                provider = Provider.objects.get(name=self.name)
                self.addCleanup(provider.logo.delete, save=False)
                self.assertTrue(provider.is_active)
                self.assertIsNone(provider.api_key)
                models = ProviderModel.objects.filter(provider=provider)
                self.assertEqual(list(models.values_list("name", flat=True)), ["model-b"])
                self.assertTrue(models.get().is_default)
                self.assertEqual(self.command.missing_api_keys[0][0], SECRET_NAME)
                Provider.objects.filter(name=self.name).delete()

    def test_initialize_generic_provider_without_api_key_keeps_the_existing_key(self):
        """Test that a provider keeps an api key Secret that was set before, e.g. in the web console."""
        with patch.object(initialize_providers.requests, "get", return_value=models_response()):
            self.initialize()
        self.initialize(api_key_secret_name="test_initialize_providers_no_such_secret")
        provider = Provider.objects.get(name=self.name)
        self.addCleanup(provider.logo.delete, save=False)
        assert provider.api_key is not None
        self.assertEqual(provider.api_key.get_secret(), "sk-test-initialize")

    def test_models_api_errors(self):
        """Test that the provider is created, without models, when its models api fails or has none."""
        responses = [
            requests.ConnectionError("down"),
            models_response(status_code=404),
            models_response(status_code=500),
            models_response(data=[]),
        ]
        for response in responses:
            with self.subTest(response=response):
                kwargs = {"side_effect": response} if isinstance(response, Exception) else {"return_value": response}
                with patch.object(initialize_providers.requests, "get", **kwargs):
                    self.initialize()
                provider = Provider.objects.get(name=self.name)
                self.addCleanup(provider.logo.delete, save=False)
                self.assertFalse(ProviderModel.objects.filter(provider=provider).exists())
        bad_json = models_response(status_code=500)
        bad_json.json.side_effect = ValueError("not json")
        with patch.object(initialize_providers.requests, "get", return_value=bad_json):
            self.initialize()
        self.assertIn("error text", self.command.stdout.getvalue())

    def test_no_user_profile(self):
        # the command handles a missing user profile, though user_profile is annotated as a UserProfile.
        self.command.user_profile = None  # type: ignore[assignment]
        self.initialize()
        self.assertFalse(Provider.objects.filter(name=self.name).exists())

    def test_each_provider(self):
        """Test that each built-in provider is initialized with its own api key, configuration and logo, which exists."""
        methods = [
            "initialize_anthropic",
            "initialize_cohere",
            "initialize_fireworks",
            "initialize_googleai",
            "initialize_metaai",
            "initialize_mistral",
            "initialize_openai",
            "initialize_togetheria",
        ]
        logos = Path(initialize_providers.__file__).resolve().parent / "data" / "logos"
        with patch.object(initialize_providers.Command, "initialize_generic_provider") as generic:
            for method in methods:
                getattr(self.command, method)()
        self.assertEqual(generic.call_count, len(methods))
        for call in generic.call_args_list:
            with self.subTest(provider=call.kwargs["name"]):
                # the Secret that a prompt's missing api key error names.
                self.assertEqual(
                    BUILTIN_PROVIDER_API_KEY_SECRET_NAMES[call.kwargs["name"]], call.kwargs["api_key_secret_name"]
                )
                self.assertTrue(call.kwargs["provider_configuration"]["base_url"].startswith("https://"))
                # the connectivity test is a GET, which a vendor's models endpoint answers, and its prompt endpoint doesn't.
                path = call.kwargs["provider_configuration"]["connectivity_test_path"]
                self.assertEqual(path, "openai/models" if call.kwargs["name"] == "googleai" else "models")
                self.assertTrue((logos / call.kwargs["name"] / call.kwargs["logo_filename"]).exists())

    def test_google_maps(self):
        """Test that the Google Maps key's Secret is found, or recorded as missing."""
        self.command.initialize_google_maps()
        missing = [entry[0] for entry in self.command.missing_api_keys]
        self.assertEqual(missing, [GOOGLE_MAPS_API_KEY_SECRET_NAME])
        self.command.missing_api_keys = []
        self.admin_secret(GOOGLE_MAPS_API_KEY_SECRET_NAME, "maps-key")
        self.command.initialize_google_maps()
        self.assertEqual(self.command.missing_api_keys, [])

    def test_admin_api_keys(self):
        """Test that the admin keys' Secrets, which read OpenAI's and Anthropic's billing, are found or recorded as missing."""
        self.command.initialize_admin_api_keys()
        missing = [entry[0] for entry in self.command.missing_api_keys]
        self.assertEqual(missing, ["anthropic_admin_api_key", "openai_admin_api_key"])
        self.command.missing_api_keys = []
        self.admin_secret("openai_admin_api_key", "openai-admin-key")
        self.command.initialize_admin_api_keys()
        missing = [entry[0] for entry in self.command.missing_api_keys]
        self.assertEqual(missing, ["anthropic_admin_api_key"])

    def test_log_missing_api_keys(self):
        """Test that the missing Secrets are logged in one banner, with how to set them, and nothing when none are."""
        with patch.object(initialize_providers.logger, "error") as error:
            self.command.log_missing_api_keys()
            error.assert_not_called()
            self.command.missing_api_key("openai_api_key", "the openai Provider", "https://example.com/keys")
            self.command.log_missing_api_keys()
        banner = error.call_args.args[0]
        self.assertIn("1 API key Secrets do not exist", banner)
        self.assertIn("openai_api_key", banner)
        self.assertIn("https://example.com/keys", banner)
        self.assertIn("bootstrap", banner)
        self.assertNotIn("SMARTER_APP_PROVIDER", banner)

    def test_google_service_account(self):
        """Test that the service account's Secret is found, recorded as missing, or reported when it isn't json."""
        self.command.initialize_google_service_account()
        self.assertEqual(self.command.missing_api_keys[0][0], GOOGLE_SERVICE_ACCOUNT_SECRET_NAME)
        self.command.missing_api_keys = []
        secret = self.admin_secret(GOOGLE_SERVICE_ACCOUNT_SECRET_NAME, json.dumps({"type": "service_account"}))
        with patch.object(initialize_providers.logger, "error") as error:
            self.command.initialize_google_service_account()
        error.assert_not_called()
        self.assertEqual(self.command.missing_api_keys, [])
        Secret.objects.filter(pk=secret.pk).delete()
        self.admin_secret(GOOGLE_SERVICE_ACCOUNT_SECRET_NAME, "not json")
        with patch.object(initialize_providers.logger, "error") as error:
            self.command.initialize_google_service_account()
        self.assertIn("not a service account's json", error.call_args_list[0].args[0])

    def test_handle(self):
        """Test that handle() initializes each provider for the smarter admin, and reports an error."""
        methods = [
            name
            for name in dir(initialize_providers.Command)
            if name.startswith("initialize_") and name != "initialize_generic_provider"
        ]
        patchers = [patch.object(initialize_providers.Command, name) for name in methods]
        mocks = [patcher.start() for patcher in patchers]
        for patcher in patchers:
            self.addCleanup(patcher.stop)
        command = initialize_providers.Command(stdout=StringIO(), stderr=StringIO())
        command.handle()
        for mock in mocks:
            mock.assert_called_once()
        # one that fails doesn't stop the others.
        for mock in mocks:
            mock.reset_mock()
            mock.side_effect = RuntimeError("failed")
        with patch.object(initialize_providers.Command, "handle_completed_failure") as failure:
            command.handle()
        for mock in mocks:
            mock.assert_called_once()
        self.assertIn("google service account", failure.call_args.kwargs["msg"])
