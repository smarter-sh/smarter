"""
Test :mod:`smarter.apps.backoffice.provider.verification`: the checks that verify a Provider, and those that verify a ProviderModel's capabilities.

The openai client, the provider's connectivity test and the web page test are mocked, so no request leaves the test.
"""

import logging
import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from django.utils import timezone
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)

from smarter.apps.backoffice.provider import receivers as provider_receivers
from smarter.apps.backoffice.provider.models import (
    Provider,
    ProviderApis,
    ProviderModel,
    ProviderModelVerification,
    ProviderModelVerificationTypes,
    ProviderStatus,
    ProviderVerification,
)
from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    ProviderRejection,
)
from smarter.apps.backoffice.provider.verification import provider as provider_checks
from smarter.apps.backoffice.provider.verification import provider_model as model_checks
from smarter.apps.core.secret.models import Secret

from .test_models import ProviderTestBase

API_KEY = "sk-test-verification"


def record(provider_verification=None, provider_model_verification=None, is_successful=False, **kwargs) -> None:
    """Record a verification's result, as set_provider_verification() and set_model_verification() do, but without their signals, whose receivers raise (see TestVerificationSignals)."""
    verification = provider_verification or provider_model_verification
    verification.is_successful = is_successful
    verification.save()


def api_error(cls: type[APIStatusError], status_code: int, message: str) -> APIStatusError:
    """Return the openai exception that the client raises when a provider responds with ``status_code``."""
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    return cls(message, response=httpx.Response(status_code, request=request), body=None)


def completion(content) -> MagicMock:
    """Return a chat completion whose first choice's message is ``content``: a string, None, or a list of content parts."""
    response = MagicMock()
    response.choices[0].message.content = content
    return response


class TestProviderVerification(ProviderTestBase):
    """Test the Provider checks, and verify_provider(), which runs them."""

    def setUp(self):
        super().setUp()
        self.provider.website_url = "https://example.com/"
        self.provider.terms_of_service_url = "https://example.com/tos"
        self.provider.docs_url = "https://example.com/docs"
        self.provider.privacy_policy_url = "https://example.com/privacy"
        self.provider.contact_email = "contact@example.com"
        self.provider.contact_email_verified = timezone.now()
        self.provider.support_email = "support@example.com"
        self.provider.support_email_verified = timezone.now()
        self.provider.logo = "logos/test.png"
        self.provider.save()
        self.accept_tos(self.provider)
        for patcher in (
            patch.dict(os.environ, {f"{self.provider.name.upper()}_API_KEY": "sk-production"}),
            patch.object(provider_checks, "set_provider_verification", record),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def checks(self):
        return [
            provider_checks.verify_provider_api_connectivity,
            provider_checks.verify_provider_logo,
            provider_checks.verify_provider_contact_email,
            provider_checks.verify_provider_support_email,
            provider_checks.verify_provider_website_url,
            provider_checks.verify_provider_terms_of_service_url,
            provider_checks.verify_provider_privacy_policy_url,
            provider_checks.verify_provider_tos_accepted,
            provider_checks.verify_provider_production_api_key,
        ]

    def test_checks_succeed(self):
        """Test that each check succeeds, records its success, and is then skipped while it is valid."""
        with (
            patch.object(Provider, "test_connectivity", return_value=True),
            patch.object(provider_checks, "test_web_page", return_value=True),
        ):
            for check in self.checks():
                with self.subTest(check=check.__name__):
                    self.assertTrue(check(provider=self.provider))
        self.assertEqual(ProviderVerification.objects.filter(provider=self.provider, is_successful=True).count(), 9)

        # a verification that succeeded an hour ago is still valid, so the check is not run again.
        ProviderVerification.objects.filter(provider=self.provider).update(
            updated_at=timezone.now() - timedelta(hours=1)
        )
        with (
            patch.object(Provider, "test_connectivity", side_effect=AssertionError("not called")),
            patch.object(provider_checks, "test_web_page", side_effect=AssertionError("not called")),
        ):
            for check in self.checks():
                with self.subTest(check=check.__name__, cached=True):
                    self.assertTrue(check(provider=self.provider))

    def test_checks_fail(self):
        """Test the checks that fail when the connectivity or web page test fails, or the logo is not an image."""
        self.provider.logo = "logos/test.txt"
        with (
            patch.object(Provider, "test_connectivity", return_value=False),
            patch.object(provider_checks, "test_web_page", return_value=False),
        ):
            for check in (
                provider_checks.verify_provider_api_connectivity,
                provider_checks.verify_provider_logo,
                provider_checks.verify_provider_website_url,
                provider_checks.verify_provider_terms_of_service_url,
                provider_checks.verify_provider_privacy_policy_url,
            ):
                with self.subTest(check=check.__name__):
                    self.assertFalse(check(provider=self.provider))

    def test_optional_fields(self):
        """A Provider passes the checks of the fields that its manifest leaves out, which send no request."""
        for field in ("website_url", "terms_of_service_url", "docs_url", "privacy_policy_url"):
            setattr(self.provider, field, None)
        for field in ("contact_email", "support_email", "contact_email_verified", "support_email_verified", "logo"):
            setattr(self.provider, field, None)
        with patch.object(provider_checks, "test_web_page", side_effect=AssertionError("not called")):
            for check in (
                provider_checks.verify_provider_logo,
                provider_checks.verify_provider_contact_email,
                provider_checks.verify_provider_support_email,
                provider_checks.verify_provider_website_url,
                provider_checks.verify_provider_terms_of_service_url,
                provider_checks.verify_provider_docs_url,
                provider_checks.verify_provider_privacy_policy_url,
            ):
                with self.subTest(check=check.__name__):
                    self.assertTrue(check(provider=self.provider))
        self.assertFalse(ProviderVerification.objects.filter(provider=self.provider).exists())

    def test_no_base_url(self):
        """A Provider without a base url fails the connectivity check, rather than raising an exception."""
        self.provider.base_url = None
        self.assertFalse(provider_checks.verify_provider_api_connectivity(provider=self.provider))

    def test_api_key(self):
        """The Provider's Secret is an API key as good as the environment's, and a Provider without either fails."""
        os.environ.pop(f"{self.provider.name.upper()}_API_KEY")
        self.assertFalse(provider_checks.verify_provider_production_api_key(provider=self.provider))
        self.provider.api_key = Secret.objects.create(
            name=f"test_provider_verification_key_{self.hash_suffix}",
            user_profile=self.user_profile,
            encrypted_value=Secret.encrypt(API_KEY),
        )
        self.addCleanup(Secret.objects.filter(pk=self.provider.api_key.pk).delete)
        self.assertTrue(provider_checks.verify_provider_production_api_key(provider=self.provider))

    def test_docs_url(self):
        """Test that a provider whose docs url is reachable passes the check."""
        with patch.object(provider_checks, "test_web_page", return_value=True):
            self.assertTrue(provider_checks.verify_provider_docs_url(provider=self.provider))

    def test_verify_provider_fails(self):
        """Test that a provider that is deprecated, suspended or flagged fails verification, and is deactivated."""
        self.provider.is_deprecated = True
        self.provider.is_suspended = True
        self.provider.is_flagged = True
        self.provider.is_active = True
        self.provider.save()
        provider_checks.verify_provider(self.provider.id)
        provider = Provider.objects.get(pk=self.provider.pk)
        self.assertEqual(provider.status, ProviderStatus.FAILED)
        self.assertFalse(provider.is_active)
        self.assertIsNone(provider_checks.verify_provider(999999999))

    def test_verify_provider_succeeds(self):
        """Test that a provider that passes every check is verified and activated."""
        with (
            patch.object(Provider, "test_connectivity", return_value=True),
            patch.object(provider_checks, "test_web_page", return_value=True),
        ):
            provider_checks.verify_provider(self.provider.id)
        provider = Provider.objects.get(pk=self.provider.pk)
        self.assertEqual(provider.status, ProviderStatus.VERIFIED)
        self.assertTrue(provider.is_active)


class TestProviderModelVerification(ProviderTestBase):
    """Test the ProviderModel checks, with a mocked openai client, and verify_provider_model()."""

    def setUp(self):
        super().setUp()
        secret = Secret.objects.create(
            name=f"test_provider_verification_key_{self.hash_suffix}",
            user_profile=self.user_profile,
            encrypted_value=Secret.encrypt(API_KEY),
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.provider.api_key = secret
        self.provider.save()
        self.model = ProviderModel.objects.create(provider=self.provider, name="gpt-4o")
        patcher = patch.object(model_checks, "openai")
        self.openai = patcher.start()
        self.addCleanup(patcher.stop)
        record_patcher = patch.object(model_checks, "set_model_verification", record)
        record_patcher.start()
        self.addCleanup(record_patcher.stop)
        self.openai.chat.completions.create.return_value = completion("Hola")
        self.openai.chat.completions.create.return_value.__iter__.return_value = iter(["chunk"])

    def reset(self):
        ProviderModelVerification.objects.filter(provider_model=self.model).delete()

    def test_checks_succeed(self):
        """Test the checks that succeed when the openai client does."""
        checks = [
            model_checks.verify_model_streaming,
            model_checks.verify_model_tools,
            model_checks.verify_model_text_input,
            model_checks.verify_model_image_input,
            model_checks.verify_model_audio_input,
            model_checks.verify_model_fine_tuning,
            model_checks.verify_model_code_interpreter,
            model_checks.verify_model_text_to_image,
            model_checks.verify_model_text_to_audio,
            model_checks.verify_model_text_to_text,
            model_checks.verify_model_translation,
        ]
        for check in checks:
            with self.subTest(check=check.__name__):
                self.openai.chat.completions.create.return_value.__iter__.return_value = iter(["chunk"])
                self.assertTrue(check(provider_model=self.model))
                # a verification that succeeded an hour ago is still valid, so the check is not run again.
                ProviderModelVerification.objects.filter(provider_model=self.model).update(
                    updated_at=timezone.now() - timedelta(hours=1)
                )
                self.assertTrue(check(provider_model=self.model))
                self.reset()

    def test_checks_fail(self):
        """Test that each check that calls the openai client fails when the client raises."""
        for method in ("create", "generate"):
            getattr(self.openai.chat.completions, method).side_effect = RuntimeError("unavailable")
        self.openai.images.generate.side_effect = RuntimeError("unavailable")
        self.openai.audio.speech.create.side_effect = RuntimeError("unavailable")
        self.openai.audio.transcriptions.create.side_effect = RuntimeError("unavailable")
        self.openai.fine_tuning.jobs.create.side_effect = RuntimeError("unavailable")
        checks = [
            model_checks.verify_model_streaming,
            model_checks.verify_model_tools,
            model_checks.verify_model_text_input,
            model_checks.verify_model_image_input,
            model_checks.verify_model_audio_input,
            model_checks.verify_model_fine_tuning,
            model_checks.verify_model_text_to_image,
            model_checks.verify_model_text_to_audio,
            model_checks.verify_model_text_to_text,
            model_checks.verify_model_translation,
            model_checks.verify_model_summarization,
            model_checks.verify_model_search,
        ]
        for check in checks:
            with self.subTest(check=check.__name__):
                self.assertFalse(check(provider_model=self.model))
        self.model.name = "not-a-code-interpreter"
        self.assertFalse(model_checks.verify_model_code_interpreter(provider_model=self.model))

    def test_api_key(self):
        """Test that the checks point the openai client at the provider, with its api key, through the egress rule."""
        with patch.object(model_checks, "configure_openai_module") as configure:
            model_checks.verify_model_streaming(provider_model=self.model)
        configure.assert_called_once_with(self.model.provider.base_url, API_KEY)

    def test_a_checks_tokens_are_charged_to_the_provider(self):
        """A check's chat completion is billed like any prompt's, so its tokens are charged to the Provider alone."""
        response = completion("Hola")
        response.usage = SimpleNamespace(prompt_tokens=12, completion_tokens=3, total_tokens=15)
        self.openai.chat.completions.create.return_value = response
        with patch.object(model_checks, "queue_create_charge") as charge:
            self.assertTrue(model_checks.verify_model_translation(provider_model=self.model))
        charge.assert_called_once_with(
            self.provider.record_locator,
            "completion",
            12,
            3,
            15,
            provider=self.provider.name,
            model=self.model.name,
            # the test's Provider has no prices, and no priced Provider shares its API host.
            priced_as=self.provider.name,
        )
        self.assertEqual(self.openai.chat.completions.create.call_args.kwargs["model"], self.model.name)

    def test_a_response_without_token_counts_is_not_charged(self):
        """A stream, or a response whose usage has no integer counts, is not charged."""
        with patch.object(model_checks, "queue_create_charge") as charge:
            model_checks.charge_verification(self.model, SimpleNamespace())
            model_checks.charge_verification(self.model, SimpleNamespace(usage=None))
            partial = SimpleNamespace(prompt_tokens=1, completion_tokens=None, total_tokens=1)
            model_checks.charge_verification(self.model, SimpleNamespace(usage=partial))
            self.assertTrue(model_checks.verify_model_text_input(provider_model=self.model))
        charge.assert_not_called()

    def test_summarization(self):
        """Test that a summary of 10 words or less succeeds."""
        self.openai.chat.completions.create.return_value = completion("A short summary of seven words here.")
        self.assertTrue(model_checks.verify_model_summarization(provider_model=self.model))

    def test_answers_without_text(self):
        """Test that a model that answers with no text, as a reasoning model that runs out of tokens does, fails translation and summarization without raising."""
        self.openai.chat.completions.create.return_value = completion(None)
        with self.assertLogs(model_checks.__name__, "ERROR") as logs:
            self.assertFalse(model_checks.verify_model_translation(provider_model=self.model))
            self.assertFalse(model_checks.verify_model_summarization(provider_model=self.model))
        output = "\n".join(logs.output)
        self.assertIn("did not translate", output)
        self.assertIn("did not summarize", output)
        self.assertNotIn("Traceback", output)
        self.assertEqual(
            self.openai.chat.completions.create.call_args.kwargs["max_completion_tokens"],
            model_checks.VERIFICATION_MAX_COMPLETION_TOKENS,
        )

    def test_answers_with_content_parts(self):
        """Test that a model whose content is a list of typed parts, as Mistral returns, passes translation and summarization: only the text parts are read."""
        thinking = {"type": "thinking", "thinking": [{"type": "text", "text": "The user wants Spanish."}]}
        translation = [thinking, {"type": "text", "text": "Hola"}]
        self.openai.chat.completions.create.return_value = completion(translation)
        self.assertTrue(model_checks.verify_model_translation(provider_model=self.model))

        summary = [thinking, SimpleNamespace(type="text", text="OpenAI builds safe AGI for humanity.")]
        self.openai.chat.completions.create.return_value = completion(summary)
        self.assertTrue(model_checks.verify_model_summarization(provider_model=self.model))

        self.assertEqual(model_checks.completion_text(completion([thinking])), "")

    def test_text_to_text_reuses_text_input(self):
        """Test that text_to_text, which runs the text_input check, does not call the provider again when text_input has just succeeded."""
        self.assertTrue(model_checks.verify_model_text_input(provider_model=self.model))
        self.assertTrue(model_checks.verify_model_text_to_text(provider_model=self.model))
        self.assertEqual(self.openai.chat.completions.create.call_count, 1)

    def test_inconclusive_errors(self):
        """Test that an error about the account or the provider, rather than the model, changes neither the model's verifications nor whether it is active."""
        request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
        errors = [
            # Anthropic reports an account without credit as a 400.
            api_error(
                BadRequestError,
                400,
                "Error code: 400 - {'error': {'code': 'invalid_request_error', 'message': 'Your credit balance is too low to access the Anthropic API.'}}",
            ),
            api_error(AuthenticationError, 401, "invalid x-api-key"),
            api_error(APIStatusError, 402, "payment required"),
            # Together AI blocks a model that it serves through a third party until the account allows it.
            api_error(
                PermissionDeniedError,
                403,
                "Error code: 403 - {'error': {'message': 'This model sends your prompts to a third-party provider, and your organization has not enabled third-party data sharing.', 'code': 'third_party_data_sharing_blocked'}}",
            ),
            api_error(
                RateLimitError, 429, "You exceeded your current quota, please check your plan and billing details."
            ),
            api_error(InternalServerError, 503, "overloaded"),
            APIConnectionError(request=request),
            APITimeoutError(request=request),
        ]
        for is_active in (True, False):
            for error in errors:
                with self.subTest(error=str(error), is_active=is_active):
                    self.reset()
                    ProviderModel.objects.filter(pk=self.model.pk).update(is_active=is_active)
                    self.openai.chat.completions.create.side_effect = error
                    with (
                        patch.object(model_checks, "set_model_verification") as recorded,
                        self.assertLogs(model_checks.__name__, "WARNING") as logs,
                    ):
                        self.assertIsNone(model_checks.verify_provider_model(self.model.id))
                    recorded.assert_not_called()
                    self.assertEqual(ProviderModel.objects.get(pk=self.model.pk).is_active, is_active)
                    self.assertIn("inconclusive", "\n".join(logs.output))

    def test_provider_text_is_not_logged(self):
        """Test that neither the inconclusive WARNING nor a failed check's ERROR logs what the provider wrote, only its status, type and code (#1298)."""
        request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
        address = "support@provider.example"
        request_id = "f1e2d3c4-request-id"

        def provider_error(cls: type[APIStatusError], status_code: int, body: dict) -> APIStatusError:
            # the openai client's message is the whole body, and its body the body's "error".
            message = f"Error code: {status_code} - {{'error': {body}, 'id': '{request_id}'}}"
            return cls(message, response=httpx.Response(status_code, request=request), body=body)

        rate_limited = provider_error(
            RateLimitError,
            429,
            {"message": f"Trial key limited. Email us at {address}.", "type": "Too Many Requests", "code": 429},
        )
        retired = provider_error(
            NotFoundError,
            404,
            {"message": f"Gone. Ask {address}.", "type": "not_found_error", "code": request_id + " " + address},
        )
        cases = [
            (rate_limited, "WARNING", "429 RateLimitError (code=429)"),
            (retired, "WARNING", "404 NotFoundError (type=not_found_error)"),
        ]
        for error, level, description in cases:
            with self.subTest(error=type(error).__name__):
                self.reset()
                self.openai.chat.completions.create.side_effect = error
                with self.assertLogs(model_checks.__name__, level) as logs:
                    model_checks.verify_provider_model(self.model.id)
                output = "\n".join(logs.output)
                self.assertIn(description, output)
                self.assertNotIn(address, output)
                self.assertNotIn(request_id, output)
                self.assertNotIn("Trial key", output)
        self.assertEqual(
            model_checks.describe_provider_error(APIConnectionError(request=request)), "APIConnectionError"
        )
        for value, expected in (
            ("rate_limit", "rate_limit"),
            (429, "429"),
            (True, None),
            ("two words", None),
            (None, None),
            ("x" * 65, None),
        ):
            with self.subTest(value=value):
                self.assertEqual(model_checks.provider_error_token(value), expected)

    def test_model_errors(self):
        """Test that an error about the model, such as a retired model or one that cannot chat, deactivates it."""
        errors = [
            api_error(NotFoundError, 404, "models/gemini-2.5-flash is no longer available to new users."),
            api_error(BadRequestError, 400, "This model only supports Interactions API."),
            api_error(PermissionDeniedError, 403, "You do not have access to this model."),
            # a listed image or video model, e.g. Meta's muse-video-2.0, can't chat (#1299).
            api_error(BadRequestError, 400, "this model does not support chat completions or responses"),
        ]
        for error in errors:
            with self.subTest(error=str(error)):
                self.reset()
                ProviderModel.objects.filter(pk=self.model.pk).update(is_active=True)
                self.openai.chat.completions.create.side_effect = error
                # the failed check is logged where it failed, and the model's failure by the
                # model_verification_failure receiver.
                with (
                    self.assertLogs(model_checks.__name__, "INFO") as logs,
                    self.assertLogs(provider_receivers.__name__, "INFO") as receiver_logs,
                ):
                    model_checks.verify_provider_model(self.model.id)
                # a provider's http error is an expected answer about the model, which is deactivated:
                # a WARNING where the check failed, without a traceback, and no ERROR anywhere (#1299).
                for log_record in logs.records + receiver_logs.records:
                    self.assertIsNone(log_record.exc_info)
                    self.assertLess(log_record.levelno, logging.ERROR)
                failed_check = [record.getMessage() for record in logs.records if record.levelno == logging.WARNING]
                self.assertTrue(any("verify_model_text_input()" in message for message in failed_check))
                # set_model_verification is replaced by record(), which sends no signal, so the
                # receiver logs only the model's own failure here.
                receiver_levels = {record.levelno for record in receiver_logs.records}
                self.assertEqual(receiver_levels, {logging.INFO})
                receiver_output = "\n".join(receiver_logs.output)
                self.assertIn("handle_model_verification_failure()", receiver_output)
                self.assertIn("so it is deactivated", receiver_output)
                self.assertFalse(ProviderModel.objects.get(pk=self.model.pk).is_active)
                self.assertFalse(
                    ProviderModelVerification.objects.get(
                        provider_model=self.model, verification_type=ProviderModelVerificationTypes.TEXT_INPUT
                    ).is_successful
                )

    def test_unexpected_error_logs_a_traceback(self):
        """Test that an exception that is not a provider's http error fails the check and is logged with its traceback."""
        self.openai.chat.completions.create.side_effect = ValueError("unexpected")
        with self.assertLogs(model_checks.__name__, "ERROR") as logs:
            self.assertFalse(model_checks.verify_model_text_input(provider_model=self.model))
        self.assertIsNotNone(logs.records[0].exc_info)
        self.assertIn("verify_model_text_input()", logs.output[0])

    def test_verify_provider_model(self):
        """Test that a model that passes its checks is activated, and one that fails is deactivated."""
        self.model.supports_summarization = False
        self.model.supports_tools = True
        self.model.save()
        model_checks.verify_provider_model(self.model.id)
        self.assertTrue(ProviderModel.objects.get(pk=self.model.pk).is_active)

        self.reset()
        self.model.supports_search = True
        self.model.save()
        model_checks.verify_provider_model(self.model.id)
        self.assertFalse(ProviderModel.objects.get(pk=self.model.pk).is_active)
        self.assertIsNone(model_checks.verify_provider_model(999999999))

    def test_verify_provider_model_without_an_api_key(self):
        """Test that the model of a provider without an API key is neither verified nor deactivated."""
        self.provider.api_key = None
        self.provider.save()
        ProviderModel.objects.filter(pk=self.model.pk).update(is_active=True, supports_text_input=True)
        self.assertIsNone(model_checks.verify_provider_model(self.model.id))
        self.openai.chat.completions.create.assert_not_called()
        self.assertTrue(ProviderModel.objects.get(pk=self.model.pk).is_active)


class TestProviderModelVerificationThroughAnotherApi(ProviderTestBase):
    """A Provider that speaks Anthropic's Messages api is checked through its ProviderApi, never the openai package."""

    def setUp(self):
        super().setUp()
        secret = Secret.objects.create(
            name=f"test_provider_verification_other_api_key_{self.hash_suffix}",
            user_profile=self.user_profile,
            encrypted_value=Secret.encrypt(API_KEY),
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.provider.api_key = secret
        self.provider.api = ProviderApis.ANTHROPIC_MESSAGES
        self.provider.save()
        self.model = ProviderModel.objects.create(provider=self.provider, name="claude-haiku-5-5")
        # the api that build_provider_api() returns: complete() answers, rejection_of() describes its errors.
        self.api = MagicMock()
        self.api.complete.return_value = completion("Hola")
        self.api.rejection_of.return_value = None
        patchers = (
            patch.object(model_checks, "build_provider_api", return_value=self.api),
            patch.object(model_checks, "openai"),
            patch.object(model_checks, "set_model_verification", record),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_check_goes_through_the_providers_api(self):
        """The request is the check's, with the model's name, sent through the api that the Provider speaks."""
        self.assertTrue(model_checks.verify_model_text_input(provider_model=self.model))
        model_checks.build_provider_api.assert_called_once_with(  # type: ignore[attr-defined]
            ProviderApis.ANTHROPIC_MESSAGES.value, self.provider.base_url, API_KEY
        )
        request = self.api.complete.call_args.args[0]
        self.assertEqual(request["model"], self.model.name)
        model_checks.openai.chat.completions.create.assert_not_called()  # type: ignore[attr-defined]

    def test_a_rejection_of_the_model_fails_the_check(self):
        """A 404 is the provider's answer about the model: the check fails, with a warning that has no provider text."""
        self.api.complete.side_effect = RuntimeError("the model claude-haiku-5-5 was not found, said the provider")
        self.api.rejection_of.return_value = ProviderRejection(status_code=404, message="not found, said the provider")
        with self.assertLogs(model_checks.__name__, "WARNING") as logs:
            self.assertFalse(model_checks.verify_model_text_input(provider_model=self.model))
        output = "\n".join(logs.output)
        self.assertIn("404 ProviderCheckRejectedError", output)
        self.assertNotIn("said the provider", output)

    def test_a_rejection_of_the_account_is_inconclusive(self):
        """A 429, a 5xx, or a 502 for a connection error says nothing about the model."""
        for status_code in (429, 502, 504):
            with self.subTest(status_code=status_code):
                self.api.complete.side_effect = RuntimeError("busy")
                self.api.rejection_of.return_value = ProviderRejection(status_code=status_code, message="busy")
                with self.assertRaises(model_checks.ProviderModelVerificationInconclusiveError):
                    model_checks.verify_model_text_input(provider_model=self.model)
                ProviderModelVerification.objects.filter(provider_model=self.model).delete()

    def test_streaming_is_inconclusive(self):
        """Another api takes whole requests only, so its streaming check leaves the verification as it was."""
        with self.assertRaises(model_checks.ProviderModelVerificationInconclusiveError):
            model_checks.verify_model_streaming(provider_model=self.model)
        self.api.complete.assert_not_called()

    def test_an_error_that_is_not_the_providers(self):
        """An error that the api doesn't describe is Smarter's: the check fails, with a traceback."""
        self.api.complete.side_effect = RuntimeError("a bug")
        with self.assertLogs(model_checks.__name__, "ERROR") as logs:
            self.assertFalse(model_checks.verify_model_text_input(provider_model=self.model))
        self.assertIn("Traceback", "\n".join(logs.output))


class TestVerificationSignals(ProviderTestBase):
    """Test that recording a verification's result, which sends a signal, works."""

    def test_set_provider_verification(self):
        """Test that a Provider check's result is recorded, and its signal, which has only the verification, is handled."""
        from smarter.apps.backoffice.provider.models import (
            ProviderVerificationTypes,  # pylint: disable=import-outside-toplevel
        )
        from smarter.apps.backoffice.provider.utils import (  # pylint: disable=import-outside-toplevel
            get_provider_verification_for_type,
            set_provider_verification,
        )

        verification = get_provider_verification_for_type(self.provider, ProviderVerificationTypes.LOGO)
        set_provider_verification(provider_verification=verification, is_successful=False)
        set_provider_verification(provider_verification=verification, is_successful=True)
        self.assertTrue(ProviderVerification.objects.get(pk=verification.pk).is_successful)

    def test_set_model_verification_success(self):
        """Test that a ProviderModel check's result is recorded, and its signal, which has only the verification, is handled."""
        from smarter.apps.backoffice.provider.models import (  # pylint: disable=import-outside-toplevel
            ProviderModelVerificationTypes,
        )
        from smarter.apps.backoffice.provider.utils import (  # pylint: disable=import-outside-toplevel
            get_model_verification_for_type,
            set_model_verification,
        )

        model = ProviderModel.objects.create(provider=self.provider, name="test-signals-model")
        verification = get_model_verification_for_type(model, ProviderModelVerificationTypes.TOOLS)
        with self.assertLogs(provider_receivers.__name__, "WARNING") as logs:
            set_model_verification(provider_model_verification=verification, is_successful=False)
        # a failed check is the provider's answer about the model, not an error (#1299).
        self.assertEqual([record.levelno for record in logs.records], [logging.WARNING])
        self.assertIn("with verification: tools", logs.output[0])
        set_model_verification(provider_model_verification=verification, is_successful=True)
        self.assertTrue(ProviderModelVerification.objects.get(pk=verification.pk).is_successful)
