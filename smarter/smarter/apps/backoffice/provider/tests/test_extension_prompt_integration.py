"""
Test that an LLMClient's extensions offer their tools to the LLM, and run the LLM's tool calls.

This tests :meth:`OpenAICompatibleHarness.handle_extensions` and the extension branch of
:meth:`OpenAICompatibleHarness.process_tool_call`, with a mocked LLM that calls the echo
fixture extension's tool.
"""

import secrets
import time
from unittest import mock

from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import SecretStr

from smarter.apps.backoffice.llmtool.extension.tests.mixins import ExtensionTestMixin
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tests.base_classes import TestPromptQueuedTasksMixin
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness import (
    OpenAICompatibleHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    tool_call_id_of,
)
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientExtensions
from smarter.common.conf import smarter_settings
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    content_text,
    reply_message,
    system_message,
    user_message,
)

PROVIDER_SETTINGS_PATCH = (
    "smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.client.smarter_settings"
)
SYSTEM_ROLE = "You are a helpful assistant."


class SettingsWithMaxToolRounds:
    """Smarter_settings, with another max_tool_rounds.

    The settings are frozen, so they can't be patched in place.
    """

    def __init__(self, max_tool_rounds: int):
        self.max_tool_rounds = max_tool_rounds

    def __getattr__(self, name: str):
        return getattr(smarter_settings, name)


CREATE_PATCH = "smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.completions.openai.chat.completions.create"
# Celery tasks that write rows that refer to the prompt, or charge for it. See the guardrail prompt tests.
PROMPT_TASK_PATCHES = ("smarter.apps.backoffice.prompt.receivers.create_prompt_history",)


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


class TestExtensionPromptIntegration(ExtensionTestMixin, TestAccountQueuedTasksMixin, TestPromptQueuedTasksMixin):
    """Test an LLMClient's extensions in a prompt."""

    llmclient: LLMClient
    prompt: Prompt

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for target in PROMPT_TASK_PATCHES:
            patcher = mock.patch(target)
            patcher.start()
            cls.addClassCleanup(patcher.stop)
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

    @classmethod
    def tearDownClass(cls):
        cls.prompt.delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def provider(self) -> OpenAICompatibleHarness:
        """Return a chat provider for the test prompt."""
        provider_orm = Provider.objects.filter(name="openai").first()
        if provider_orm is None:
            self.skipTest("the platform's openai Provider does not exist.")
        return OpenAICompatibleHarness(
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

    def test_tool_call(self):
        """The LLM is offered the extension's tools, and its call to one is answered with the tool's result."""
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        tool_call = ChatCompletionMessageToolCall(
            id="call_1", type="function", function=Function(name="ext_echo_echo", arguments='{"text": "banana"}')
        )
        provider = self.provider()
        with mock.patch(
            CREATE_PATCH, side_effect=[completion(tool_calls=[tool_call]), completion("hello banana")]
        ) as create:
            provider.harness(self.user_profile, self.prompt, self.data("Echo banana."))
        offered = [tool["function"]["name"] for tool in create.call_args_list[0].kwargs["tools"]]
        self.assertIn("ext_echo_echo", offered)
        second_request = create.call_args_list[1].kwargs["messages"]
        tool_messages = [m for m in second_request if role_of(m) == OpenAIMessageKeys.TOOL_MESSAGE_KEY]
        self.assertIn("hello banana", content_text(content_of(tool_messages[0])))
        serialized = provider.serialized_tool_calls[0]  # type: ignore[index]
        self.assertEqual(
            serialized[_InternalKeys.SMARTER_EXTENSION_KEY],
            {"id": extension.pk, "slug": "echo", "version": "1.0.0", "tool": "echo"},
        )
        self.assertEqual(provider.tool_display_name("ext_echo_echo"), "echo")
        provider_messages = provider.messages
        assert provider_messages is not None
        smarter_messages = [
            content_of(m) for m in provider_messages if role_of(m) == OpenAIMessageKeys.SMARTER_MESSAGE_KEY
        ]
        self.assertTrue(any("tools of these extensions: echo" in str(m) for m in smarter_messages))

    @staticmethod
    def echo_call(n: int) -> ChatCompletionMessageToolCall:
        """Return the LLM's call to the echo extension's tool."""
        return ChatCompletionMessageToolCall(
            id=f"call_{n}", type="function", function=Function(name="ext_echo_echo", arguments=f'{{"text": "word{n}"}}')
        )

    def test_more_than_one_round_of_tool_calls(self):
        """The LLM is offered its tools again after a round of tool calls, e.g. a forecast and then an image search."""
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        provider = self.provider()
        responses = [
            completion(tool_calls=[self.echo_call(1)]),
            completion(tool_calls=[self.echo_call(2)]),
            completion("done"),
        ]
        with mock.patch(CREATE_PATCH, side_effect=responses) as create:
            provider.harness(self.user_profile, self.prompt, self.data("Echo twice."))
        self.assertEqual(create.call_count, 3)
        # the second request offers the tools again, and answers the first call.
        second = create.call_args_list[1].kwargs
        self.assertIn("tools", second)
        tool_ids = [
            tool_call_id_of(m)
            for m in create.call_args_list[2].kwargs["messages"]
            if role_of(m) == OpenAIMessageKeys.TOOL_MESSAGE_KEY
        ]
        self.assertEqual(tool_ids, ["call_1", "call_2"])
        self.assertEqual(len(provider.serialized_tool_calls), 2)  # type: ignore[arg-type]
        self.assertEqual(provider.second_response.choices[0].message.content, "done")  # type: ignore[union-attr]
        # every response is charged.
        provider_messages = provider.messages
        assert provider_messages is not None
        charges = [m for m in provider_messages if "prompt charges" in str(content_of(m))]
        self.assertEqual(len(charges), 3)

    def test_tool_rounds_are_limited(self):
        """After max_tool_rounds requests with tools, the LLM is sent the results without tools, so that it answers."""
        rounds = smarter_settings.max_tool_rounds
        self.assertEqual(rounds, 5)
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        provider = self.provider()
        responses = [completion(tool_calls=[self.echo_call(n)]) for n in range(rounds)] + [completion("done")]
        with mock.patch(CREATE_PATCH, side_effect=responses) as create:
            provider.harness(self.user_profile, self.prompt, self.data("Echo forever."))
        self.assertEqual(create.call_count, rounds + 1)
        for call in create.call_args_list[:rounds]:
            self.assertIn("tools", call.kwargs)
        self.assertNotIn("tools", create.call_args_list[-1].kwargs)
        self.assertEqual(provider.second_response.choices[0].message.content, "done")  # type: ignore[union-attr]

    def test_tool_rounds_follow_the_setting(self):
        """The limit is smarter_settings.max_tool_rounds, so a platform can allow longer chains of tool calls."""
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        provider = self.provider()
        responses = [completion(tool_calls=[self.echo_call(n)]) for n in range(2)] + [completion("done")]
        with (
            mock.patch(CREATE_PATCH, side_effect=responses) as create,
            mock.patch(PROVIDER_SETTINGS_PATCH, SettingsWithMaxToolRounds(2)),
        ):
            provider.harness(self.user_profile, self.prompt, self.data("Echo twice."))
        self.assertEqual(create.call_count, 3)
        self.assertNotIn("tools", create.call_args_list[-1].kwargs)

    def test_disabled_extension_is_reported(self):
        """A disabled extension's tools are not offered, and the user is told why."""
        extension = self.install_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        provider = self.provider()
        with mock.patch(CREATE_PATCH, return_value=completion("ok")) as create:
            provider.harness(self.user_profile, self.prompt, self.data("Hi."))
        self.assertNotIn("tools", create.call_args.kwargs)
        provider_messages = provider.messages
        assert provider_messages is not None
        errors = [content_of(m) for m in provider_messages if role_of(m) == OpenAIMessageKeys.SMARTER_ERROR_KEY]
        self.assertTrue(any("could not use the echo extension: the extension is disabled" in str(m) for m in errors))

    def test_no_extensions(self):
        """An LLMClient without extensions has no extension toolkit."""
        provider = self.provider()
        provider.prompt = self.prompt
        provider.handle_extensions()
        self.assertIsNone(provider.extension_toolkit)
        provider._chat = None  # pylint: disable=protected-access
        provider.handle_extensions()
        self.assertIsNone(provider.extension_toolkit)
