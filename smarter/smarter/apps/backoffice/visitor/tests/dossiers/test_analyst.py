"""Test :mod:`smarter.apps.backoffice.visitor.dossiers.analyst`, with a fake OpenAI or Anthropic client."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import openai
from anthropic.types import Message, TextBlock, Usage

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
)
from smarter.apps.backoffice.visitor.dossiers.analyst import (
    ANALYSIS_TIMEOUT_SECONDS,
    MAXIMUM_TEXT_LENGTH,
    DossierAnalysisError,
    analysis_completion,
    image_messages,
    text_messages,
)
from smarter.apps.backoffice.visitor.dossiers.vocabulary import (
    IMAGE_LABELS,
    TEXT_LABELS,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase

from .data import IMAGE_URL

OPENAI_API_MODULE = "smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.api"


class TestAnalystMessages(SmarterTestBase):
    """Test the messages that ask the analyst for labels."""

    def test_text_messages(self):
        messages = text_messages("x" * (MAXIMUM_TEXT_LENGTH + 10))
        request = json.loads(messages[1]["content"])  # type: ignore[arg-type]
        self.assertEqual(len(request["content"]), MAXIMUM_TEXT_LENGTH)
        self.assertEqual(request["labels"]["tone"], list(TEXT_LABELS["tone"]))

    def test_image_messages(self):
        user = image_messages(IMAGE_URL)[1]
        parts = user.get("content")
        assert isinstance(parts, list)
        request = json.loads(parts[0]["text"])  # type: ignore[index]
        self.assertEqual(request["words_in_its_url"], ["alpine", "lake", "sunset"])
        self.assertEqual(request["labels"]["style"], list(IMAGE_LABELS["style"]))
        self.assertEqual(parts[1]["image_url"]["url"], IMAGE_URL)  # type: ignore[index]


class TestAnalysisCompletion(TestAccountMixin):
    """Test the call to the platform's default model, with a fake OpenAI client."""

    def setUp(self):
        super().setUp()
        self.llmclient = LLMClient.objects.create(
            name=f"test_analysis_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)

    def provider(self, api_key: str = "sk-test", api: str = OPENAI_CHAT_COMPLETIONS) -> MagicMock:
        """A Provider, with an api key or none."""
        provider = MagicMock()
        provider.name = "openai"
        provider.record_locator = "provider-rabc"
        provider.base_url = ""
        provider.api = api
        if api_key:
            provider.api_key.get_secret.return_value = api_key
        else:
            provider.api_key = None
        return provider

    def test_without_a_provider(self):
        with patch("smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user", return_value=None):
            with self.assertRaisesRegex(DossierAnalysisError, "not found"):
                analysis_completion(self.llmclient, text_messages("x"))

    def test_without_an_api_key(self):
        with patch(
            "smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user",
            return_value=self.provider(""),
        ):
            with self.assertRaisesRegex(DossierAnalysisError, "no API key"):
                analysis_completion(self.llmclient, text_messages("x"))

    def test_a_reply(self):
        response = SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7),
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"tone": "warm"}'))],
        )
        client = MagicMock()
        client.chat.completions.create.return_value = response
        with (
            patch(
                "smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user",
                return_value=self.provider(),
            ),
            patch(f"{OPENAI_API_MODULE}.openai.OpenAI", return_value=client) as build_client,
        ):
            reply, usage = analysis_completion(self.llmclient, text_messages("x"))
        self.assertEqual(reply, '{"tone": "warm"}')
        self.assertEqual((usage.provider_locator, usage.total_tokens), ("provider-rabc", 7))
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        client_kwargs = build_client.call_args.kwargs
        self.assertEqual((client_kwargs["timeout"], client_kwargs["max_retries"]), (ANALYSIS_TIMEOUT_SECONDS, 1))
        self.assertIsNone(client_kwargs["base_url"])

    def test_a_reply_from_anthropic(self):
        """A default Provider of Anthropic's api analyzes through it, and its fenced JSON reply is unwrapped."""
        reply = Message(
            id="msg_1",
            type="message",
            role="assistant",
            model="claude-haiku-5-5",
            content=[TextBlock(type="text", text='```json\n{"tone": "warm"}\n```')],
            stop_reason="end_turn",
            usage=Usage(input_tokens=5, output_tokens=2),
        )
        with (
            patch(
                "smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user",
                return_value=self.provider(api=ANTHROPIC_MESSAGES),
            ),
            patch("anthropic.resources.messages.Messages.create", return_value=reply),
        ):
            text, usage = analysis_completion(self.llmclient, text_messages("x"))
        self.assertEqual(text, '{"tone": "warm"}')
        self.assertEqual(usage.total_tokens, 7)

    def test_a_failed_call(self):
        client = MagicMock()
        client.chat.completions.create.side_effect = openai.APIConnectionError(request=MagicMock())
        with (
            patch(
                "smarter.apps.backoffice.provider.models.get_cached_active_provider_for_user",
                return_value=self.provider(),
            ),
            patch(f"{OPENAI_API_MODULE}.openai.OpenAI", return_value=client),
        ):
            with self.assertRaisesRegex(DossierAnalysisError, "failed"):
                analysis_completion(self.llmclient, text_messages("x"))
