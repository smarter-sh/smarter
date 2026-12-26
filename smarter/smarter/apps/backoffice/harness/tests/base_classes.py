"""A base class for tests that run a prompt of an LLMClient through the harness, with an LLM whose responses are faked."""

import secrets
import time

from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import SecretStr

from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.llmtool.extension.tests.mixins import ExtensionTestMixin
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.prompt.tests.thread_rows import store_thread
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib.openai.messages import (
    reply_message,
    system_message,
    user_message,
)

SYSTEM_ROLE = "You are a helpful assistant."

CREATE_PATCH = "smarter.apps.backoffice.provider.services.text_completion.apis.openai.openai.chat.completions.create"


class SettingsWithMaxToolRounds:
    """Smarter_settings, with another max_tool_rounds.

    The settings are frozen, so they can't be patched in place.
    """

    def __init__(self, max_tool_rounds: int):
        self.max_tool_rounds = max_tool_rounds

    def __getattr__(self, name: str):
        return getattr(smarter_settings, name)


def completion(content: str = "", tool_calls=None) -> ChatCompletion:
    """Return an LLM's chat completion, with a reply or tool calls."""
    return ChatCompletion(
        id="test",
        model="gpt-6-luna",
        choices=[
            Choice(
                message=reply_message(content or None, tool_calls=tool_calls),
                finish_reason="tool_calls" if tool_calls else "stop",
                index=0,
            )
        ],
        usage=CompletionUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
        created=int(time.time()),
        object="chat.completion",
    )


class ExtensionPromptTestBase(ExtensionTestMixin, TestAccountQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """An LLMClient that may use the echo extension, a chat session of it, and a harness for its prompts."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclient = LLMClient.objects.create(
            name="test_extension_prompt_llmclient", user_profile=cls.user_profile, deployed=False, app_name="Smarter"
        )
        cls.prompt = Prompt.objects.create(
            session_key=secrets.token_hex(32),
            user_profile=cls.user_profile,
            llmclient=cls.llmclient,
            ip_address="192.1.1.1",
            user_agent="unit test",
            url="https://www.test.com",
        )

    def setUp(self):
        super().setUp()
        # the class's tests share one session: each starts with an empty thread.
        store_thread(self.prompt, [])

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def provider(self) -> SmarterHarness:
        """Return a chat provider for the test prompt."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        return SmarterHarness(
            provider=provider_orm,
            provider_name="openai",
            base_url="https://api.example.com/v1/",
            api_key=SecretStr("sk-test"),
            default_model="gpt-6-luna",
        )

    def data(self, text: str) -> dict:
        """Return the request body of a prompt."""
        return {
            "session_key": self.prompt.session_key,
            "messages": [system_message(SYSTEM_ROLE), user_message(text)],
        }

    @staticmethod
    def echo_call(n: int) -> ChatCompletionMessageToolCall:
        """Return the LLM's call to the echo extension's tool."""
        return ChatCompletionMessageToolCall(
            id=f"call_{n}", type="function", function=Function(name="ext_echo_echo", arguments=f'{{"text": "word{n}"}}')
        )
