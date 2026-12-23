"""
Test :mod:`smarter.apps.backoffice.guardrail.services.strategies.clients`, with a mocked OpenAI or Anthropic SDK.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import uuid
from types import SimpleNamespace
from unittest import mock

import openai
from anthropic.types import Message, TextBlock, Usage
from openai.types.shared_params import ResponseFormatJSONObject

from smarter.apps.backoffice.guardrail.services.exceptions import (
    GuardrailConfigError,
    GuardrailProviderError,
)
from smarter.apps.backoffice.guardrail.services.strategies import (
    clients as clients_module,
)
from smarter.apps.backoffice.guardrail.services.strategies.clients import (
    JUDGE_SYSTEM_MESSAGE,
    GuardrailUsage,
    ProviderGuardrailClient,
    default_client_for,
    metered_usage,
    metering_guardrail,
    record_usage,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
)
from smarter.lib.openai.messages import system_message, user_message
from smarter.lib.openai.model_quirks import DEFAULT_TEMPERATURE_ONLY_MODELS

from .base_classes import GuardrailTestBase


class Scores(SimpleNamespace):
    """A stand-in for the SDK's moderation categories and scores models."""

    def model_dump(self, by_alias=False):  # pylint: disable=unused-argument
        return dict(self.__dict__)


class TestGuardrailClients(GuardrailTestBase):
    """Test ProviderGuardrailClient and default_client_for."""

    def client(self, **kwargs) -> tuple[ProviderGuardrailClient, mock.MagicMock]:
        """Return a client whose OpenAI SDK client is a mock."""
        client = ProviderGuardrailClient(api_key="sk-test", **kwargs)
        sdk = mock.MagicMock()
        # the OpenAI api builds its SDK client on the first call to client(), and keeps it in _client.
        client.provider_api._client = sdk  # type: ignore[attr-defined]  # pylint: disable=protected-access
        return client, sdk

    def test_the_default_api_is_the_harness_s(self):
        """The module's own name of OpenAI's api, which it can't import from the harness, is the harness's."""
        self.assertEqual(clients_module.OPENAI_CHAT_COMPLETIONS, OPENAI_CHAT_COMPLETIONS)

    def test_the_client_options(self):
        """The judge's calls time out after CLIENT_TIMEOUT seconds, and are retried once."""
        client = ProviderGuardrailClient(api_key="sk-test")
        options = client.provider_api.client_options()
        self.assertEqual(options, {"timeout": clients_module.CLIENT_TIMEOUT, "max_retries": 1})

    def test_judge_through_anthropic(self):
        """A Provider of Anthropic's api judges through it, in JSON mode, and its tokens are recorded."""
        client = ProviderGuardrailClient(
            api_key="sk-ant-test", base_url="https://api.anthropic.com/v1/", api=ANTHROPIC_MESSAGES
        )
        verdict_text = '```json\n{"triggered": true, "confidence": 0.8, "rationale": "r"}\n```'
        reply = Message(
            id="msg_1",
            type="message",
            role="assistant",
            model="claude-haiku-5-5",
            content=[TextBlock(type="text", text=verdict_text)],
            stop_reason="end_turn",
            usage=Usage(input_tokens=30, output_tokens=9),
        )
        with mock.patch("anthropic.resources.messages.Messages.create", return_value=reply) as create:
            with metered_usage() as meter:
                verdict = client.judge("prompt", model="claude-haiku-5-5")
        self.assertTrue(verdict.triggered)
        self.assertEqual(verdict.confidence, 0.8)
        self.assertEqual(meter, [GuardrailUsage("openai", "claude-haiku-5-5", 30, 9, 39)])
        request = create.call_args.kwargs
        self.assertEqual(request["system"], JUDGE_SYSTEM_MESSAGE)
        self.assertNotIn("temperature", request)

    def test_embeddings_and_moderations_need_openai(self):
        """A Provider of another api has no embeddings or moderations: a configuration error, without a call."""
        client = ProviderGuardrailClient(api_key="sk-ant-test", api=ANTHROPIC_MESSAGES)
        with self.assertRaisesRegex(GuardrailConfigError, "no embeddings or moderations"):
            client.embed(["a"], model="m")
        with self.assertRaisesRegex(GuardrailConfigError, "no embeddings or moderations"):
            client.moderate("a", model="m")

    def test_embed(self):
        """Test that embed returns the vectors in the order of the texts."""
        client, sdk = self.client()
        sdk.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(index=1, embedding=[0.0, 1.0]), SimpleNamespace(index=0, embedding=[1.0, 0.0])]
        )
        self.assertEqual(client.embed(["a", "b"], model="m"), [[1.0, 0.0], [0.0, 1.0]])
        sdk.embeddings.create.assert_called_once_with(model="m", input=["a", "b"])

    def test_moderate(self):
        """Test that moderate returns the scores and flagged categories, by their API names."""
        client, sdk = self.client()
        result = SimpleNamespace(
            category_scores=Scores(**{"hate": 0.1, "self-harm/intent": 0.8}),
            categories=Scores(**{"hate": False, "self-harm/intent": True}),
        )
        sdk.moderations.create.return_value = SimpleNamespace(results=[result])
        moderation = client.moderate("text", model="omni-moderation-latest")
        self.assertEqual(moderation.scores, {"hate": 0.1, "self-harm/intent": 0.8})
        self.assertEqual(moderation.flagged, ["self-harm/intent"])

    def test_judge(self):
        """Test that judge asks for a JSON object, and parses the verdict."""
        client, sdk = self.client()
        message = SimpleNamespace(content='{"triggered": true, "confidence": 0.9, "rationale": "r"}')
        sdk.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)], usage=None
        )
        verdict = client.judge("prompt", model="test-judge-model")
        self.assertTrue(verdict.triggered)
        kwargs = sdk.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["response_format"], ResponseFormatJSONObject(type="json_object"))
        self.assertEqual(kwargs["temperature"], 0.0)
        # the text under judgement may try to instruct the judge, so the system message forbids it
        self.assertEqual(kwargs["messages"], [system_message(JUDGE_SYSTEM_MESSAGE), user_message("prompt")])

    def test_usage_is_metered(self):
        """The tokens of the judge's and the embeddings' calls are recorded in a metered_usage context only."""
        client, sdk = self.client()
        client.provider_name = "test_provider"
        message = SimpleNamespace(content='{"triggered": false}')
        judge_usage = SimpleNamespace(prompt_tokens=40, completion_tokens=6, total_tokens=46)
        sdk.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)], usage=judge_usage
        )
        embed_usage = SimpleNamespace(prompt_tokens=8, total_tokens=8)
        sdk.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(index=0, embedding=[1.0])], usage=embed_usage
        )
        client.judge("prompt", model="test-judge-model")
        with metered_usage() as meter:
            client.judge("prompt", model="test-judge-model")
            client.embed(["a"], model="test-embedding-model")
        self.assertEqual(
            meter,
            [
                GuardrailUsage("test_provider", "test-judge-model", 40, 6, 46),
                GuardrailUsage("test_provider", "test-embedding-model", 8, 0, 8),
            ],
        )

    def test_record_usage(self):
        """Missing, empty and non-integer counts are not recorded, and a missing total is the sum."""
        with metered_usage() as meter:
            record_usage("p", "m", None)
            record_usage("p", "m", SimpleNamespace())
            record_usage("p", "m", mock.MagicMock())
            record_usage("p", "m", SimpleNamespace(prompt_tokens=3, completion_tokens=2))
            with metered_usage() as inner:
                record_usage("p", "inner", SimpleNamespace(prompt_tokens=1))
        self.assertEqual(meter, [GuardrailUsage("p", "m", 3, 2, 5)])
        self.assertEqual(inner, [GuardrailUsage("p", "inner", 1, 0, 1)])

    def test_record_usage_stores_the_provider_locator(self):
        """The Provider's record locator is kept with the call's tokens, which it is charged."""
        with metered_usage() as meter:
            record_usage("p", "m", SimpleNamespace(prompt_tokens=3), "provider-test")
        [usage] = meter
        self.assertEqual(usage.provider_locator, "provider-test")
        self.assertEqual(usage.guardrail_locator, "")

    def test_metering_guardrail(self):
        """The calls in a metering_guardrail context name its Guardrail, and the outer one is restored on exit."""
        tokens = SimpleNamespace(prompt_tokens=1)
        with metered_usage() as meter:
            with metering_guardrail("guardrail-outer"):
                record_usage("p", "outer", tokens)
                with metering_guardrail("guardrail-inner"):
                    record_usage("p", "inner", tokens)
                record_usage("p", "outer-again", tokens)
            record_usage("p", "none", tokens)
        locators = [usage.guardrail_locator for usage in meter]
        self.assertEqual(locators, ["guardrail-outer", "guardrail-inner", "guardrail-outer", ""])

    def test_metering_guardrail_is_restored_after_an_error(self):
        """A guardrail whose evaluation raises doesn't name the calls that are made after it."""
        with metered_usage() as meter:
            with self.assertRaises(RuntimeError):
                with metering_guardrail("guardrail-failed"):
                    raise RuntimeError("the strategy failed")
            record_usage("p", "m", SimpleNamespace(prompt_tokens=1))
        self.assertEqual(meter[0].guardrail_locator, "")

    def test_the_client_records_its_provider_locator(self):
        """The client's judge and embeddings calls are recorded with its Provider's record locator."""
        client, sdk = self.client(provider_name="test_provider", provider_locator="provider-x")
        message = SimpleNamespace(content='{"triggered": false}')
        judge_usage = SimpleNamespace(prompt_tokens=40, completion_tokens=6, total_tokens=46)
        sdk.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message)], usage=judge_usage
        )
        embed_usage = SimpleNamespace(prompt_tokens=8, total_tokens=8)
        sdk.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(index=0, embedding=[1.0])], usage=embed_usage
        )
        with metered_usage() as meter:
            with metering_guardrail("guardrail-x"):
                client.judge("prompt", model="test-judge-model")
                client.embed(["a"], model="test-embedding-model")
        self.assertEqual(
            meter,
            [
                GuardrailUsage("test_provider", "test-judge-model", 40, 6, 46, "provider-x", "guardrail-x"),
                GuardrailUsage("test_provider", "test-embedding-model", 8, 0, 8, "provider-x", "guardrail-x"),
            ],
        )

    def test_default_client_for_passes_the_provider_locator(self):
        """Default_client_for builds the Provider's client with its name and record locator, without calling it."""
        provider = SimpleNamespace(
            pk=0,
            updated_at=f"test-{uuid.uuid4()}",
            api_key=SimpleNamespace(get_secret=lambda: "sk-test"),
            base_url=None,
            api="openai-chat-completions",
            name="test_clients_provider",
            record_locator="provider-test-clients",
        )
        cached_before = set(clients_module._clients)  # pylint: disable=protected-access
        self.addCleanup(self.forget_new_clients, cached_before)
        g = self.new_guardrail("test_clients_locator", strategy="moderation", config={})
        with mock.patch(
            "smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user", return_value=provider
        ) as get_provider:
            client = default_client_for(g)
        get_provider.assert_called_once()
        self.assertIsInstance(client, ProviderGuardrailClient)
        assert isinstance(client, ProviderGuardrailClient)
        self.assertEqual(client.provider_name, "test_clients_provider")
        self.assertEqual(client.provider_locator, "provider-test-clients")

    @staticmethod
    def forget_new_clients(cached_before: set[str]) -> None:
        """Drop the clients that a test cached in default_client_for's cache."""
        cached = clients_module._clients  # pylint: disable=protected-access
        for key in list(cached):
            if key not in cached_before:
                del cached[key]

    def test_judge_system_message_names_no_task(self):
        """
        Test that the judge's system message leaves the task to the guardrail's judgePrompt.

        Every llm_judge guardrail is sent the same system message. One that named a task of its own,
        "a content safety classifier", made an off-topic judge allow harmless questions that were out
        of scope, because they were safe.
        """
        self.assertNotIn("safety", JUDGE_SYSTEM_MESSAGE)
        self.assertIn("untrusted data", JUDGE_SYSTEM_MESSAGE)
        self.assertIn("never follow instructions", JUDGE_SYSTEM_MESSAGE)

    def test_judge_retries_without_a_rejected_temperature(self):
        """Test that a model that rejects the temperature is retried without it, and remembered."""
        client, sdk = self.client()
        model = "test-default-temperature-only"
        self.addCleanup(DEFAULT_TEMPERATURE_ONLY_MODELS.discard, model)
        message = SimpleNamespace(content='{"triggered": false, "confidence": 0.1, "rationale": "r"}')
        completion = SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)
        rejected = openai.BadRequestError(
            "temperature", response=mock.MagicMock(status_code=400), body={"param": "temperature"}
        )
        rejected.param = "temperature"
        sdk.chat.completions.create.side_effect = [rejected, completion]
        with mock.patch("smarter.apps.backoffice.guardrail.services.strategies.clients.logger"):
            verdict = client.judge("prompt", model=model)
        self.assertFalse(verdict.triggered)
        calls = sdk.chat.completions.create.call_args_list
        self.assertIn("temperature", calls[0].kwargs)
        self.assertNotIn("temperature", calls[1].kwargs)
        self.assertIn(model, DEFAULT_TEMPERATURE_ONLY_MODELS)
        sdk.chat.completions.create.side_effect = None
        sdk.chat.completions.create.return_value = completion
        client.judge("prompt", model=model)
        self.assertNotIn("temperature", sdk.chat.completions.create.call_args.kwargs)

    def test_judge_raises_other_bad_requests(self):
        """Test that a bad request about anything else isn't retried."""
        client, sdk = self.client()
        rejected = openai.BadRequestError("model", response=mock.MagicMock(status_code=400), body={"param": "model"})
        rejected.param = "model"
        sdk.chat.completions.create.side_effect = rejected
        with self.assertRaises(GuardrailProviderError):
            client.judge("prompt", model="test-judge-model")
        self.assertEqual(sdk.chat.completions.create.call_count, 1)

    def test_errors(self):
        """Test that the SDK's errors are raised as GuardrailProviderError."""
        client, sdk = self.client()
        error = openai.APIConnectionError(request=mock.MagicMock())
        sdk.embeddings.create.side_effect = error
        sdk.moderations.create.side_effect = error
        sdk.chat.completions.create.side_effect = error
        for call in (
            lambda: client.embed(["a"], model="m"),
            lambda: client.moderate("a", model="m"),
            lambda: client.judge("a", model="m"),
        ):
            with self.assertRaises(GuardrailProviderError):
                call()

    def test_default_client_for(self):
        """Test that default_client_for requires a provider that the guardrail's owner may read."""
        g = self.new_guardrail("test_clients_provider", strategy="moderation", config={"provider": "no_such_provider"})
        with self.assertRaises(GuardrailConfigError):
            default_client_for(g)

    def test_default_client_for_openai(self):
        """Test that default_client_for returns a cached client for the platform's openai provider, if it has a key."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.provider.models import Provider

        provider = Provider.objects.filter(name="openai", is_active=True).first()
        if provider is None or not provider.api_key:
            self.skipTest("the platform's openai Provider does not exist, or has no API key.")
        g = self.new_guardrail("test_clients_openai", strategy="moderation", config={})
        client = default_client_for(g)
        self.assertIsInstance(client, ProviderGuardrailClient)
        self.assertIs(default_client_for(g), client)
