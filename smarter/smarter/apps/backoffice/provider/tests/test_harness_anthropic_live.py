"""
A prompt through Anthropic's Messages api, live: real, billed requests from the whole harness to api.anthropic.com.

The harness keeps its conversation in OpenAI's Chat Completions types, and a Provider whose ``api`` is
``anthropic-messages`` sends each request through
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.anthropic.api.AnthropicMessagesApi`,
which translates it (ADR-045). The unit tests check the translation against Anthropic's types; this one checks it
against Anthropic itself: that the tools, the tool call, its result and the answer survive the round trip, and that
the prompt's tokens are charged.

It is tagged ``vendor`` and skipped unless it is asked for, since it sends two small requests to Claude Haiku 5.5 with
the Smarter admin's Anthropic api key Secret, ``anthropic_api_key``:

.. code-block:: console

    SMARTER_TEST_VENDOR=true make docker-test LABELS=smarter.apps.backoffice.provider.tests.test_harness_anthropic_live

Run it when the Anthropic api, its translation, or the harness's tool calls change.
"""

import secrets

from django.test import tag
from openai.types.chat import ChatCompletion
from pydantic import SecretStr

from smarter.apps.backoffice.llmtool.extension.tests.mixins import ExtensionTestMixin
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.const import BUILTIN_PROVIDER_API_KEY_SECRET_NAMES
from smarter.apps.backoffice.provider.models import Provider, ProviderApis
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientExtensions
from smarter.lib.openai.messages import system_message, user_message
from smarter.tests.runner import VENDOR

API_KEY_SECRET_NAME = BUILTIN_PROVIDER_API_KEY_SECRET_NAMES["anthropic"]
MODEL = "claude-haiku-5-5"
"""Anthropic's least expensive current model: the test checks the api, not the model's intelligence."""
BASE_URL = "https://api.anthropic.com"
WORD = "banana"
"""What the LLM asks the echo tool to echo, and must then repeat."""


def anthropic_api_key() -> str:
    """The Smarter admin's Anthropic api key, or an empty string if the platform has none."""
    user_profile = smarter_cached_objects.smarter_admin_user_profile
    secret = Secret.objects.filter(name=API_KEY_SECRET_NAME, user_profile=user_profile).first()
    if secret is None:
        return ""
    api_key = secret.get_secret(update_last_accessed=False) or ""
    return api_key


@tag(VENDOR)
class TestHarnessAnthropicLive(ExtensionTestMixin, TestAccountQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """One prompt, with a tool call, from the harness to Anthropic's Messages api and back."""

    provider_orm: Provider
    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider_orm = Provider.objects.create(
            name=f"test_anthropic_live_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A Provider that speaks Anthropic's Messages api, for a live test.",
            base_url=BASE_URL,
            api=ProviderApis.ANTHROPIC_MESSAGES,
        )
        cls.llmclient = LLMClient.objects.create(
            name=f"test_anthropic_live_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            deployed=False,
            app_name="Smarter",
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        cls.provider_orm.delete()
        super().tearDownClass()

    def harness(self) -> SmarterHarness:
        """A harness for the test's Provider, with the platform's real Anthropic api key."""
        api_key = anthropic_api_key()
        if not api_key:
            raise self.failureException(
                f"the live Anthropic test needs the Smarter admin's Secret {API_KEY_SECRET_NAME}"
            )
        harness = SmarterHarness(
            provider=self.provider_orm,
            provider_name=self.provider_orm.name,
            base_url=BASE_URL,
            api_key=SecretStr(api_key),
            default_model=MODEL,
        )
        return harness

    def test_a_prompt_with_a_tool_call(self):
        """Claude calls the echo Extension's tool, gets its result, and answers with it, and the prompt is charged."""
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        harness = self.harness()
        data = {
            "session_key": self.prompt.session_key,
            "messages": [
                system_message("You are a test. Always use the tools you are given when asked to."),
                user_message(f"Use the echo tool to echo the word {WORD}, then tell me exactly what it returned."),
            ],
        }

        harness.harness(self.user_profile, self.prompt, data)

        # the tool call went through the Messages api's tool_use and tool_result blocks, and back.
        serialized = harness.serialized_tool_calls or []
        called = [tool_call[_InternalKeys.SMARTER_EXTENSION_KEY]["tool"] for tool_call in serialized]
        self.assertIn("echo", called)
        # the answer that follows the tool's result is Claude's text, in OpenAI's types.
        answer = harness.second_response
        self.assertIsInstance(answer, ChatCompletion)
        assert isinstance(answer, ChatCompletion)
        self.assertTrue(answer.model.startswith(MODEL), answer.model)
        content = answer.choices[0].message.content or ""
        self.assertIn(WORD, content.lower())
        self.assertIsNotNone(answer.usage)
        # each of the two requests' tokens is charged, priced as the Provider's API host's.
        charges = self.account_tasks["create_charge"].delay.call_args_list
        self.assertTrue(charges)
        charged_models = {charge.kwargs["model"] for charge in charges}
        self.assertEqual(len(charged_models), 1)
        self.assertTrue(charged_models.pop().startswith(MODEL))
        self.assertTrue(all(charge.kwargs["total_tokens"] > 0 for charge in charges))
