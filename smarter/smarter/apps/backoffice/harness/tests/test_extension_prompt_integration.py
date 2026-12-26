"""
Test that an LLMClient's extensions offer their tools to the LLM, and run the LLM's tool calls.

This tests the Extensions' toolkit loader, through the harness, and the extension branch of
:meth:`SmarterHarness.process_tool_call`, with a mocked LLM that calls the echo
fixture extension's tool.
"""

from unittest import mock

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)

from smarter.apps.backoffice.harness.signals import llm_tool_rounds_exhausted
from smarter.apps.backoffice.llmtool.toolkit_loaders import EXTENSIONS, toolkit_loader
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    tool_call_id_of,
)
from smarter.apps.frontoffice.llmclient.models import LLMClientExtensions
from smarter.common.conf import smarter_settings
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    content_text,
)

from .base_classes import (
    CREATE_PATCH,
    ExtensionPromptTestBase,
    SettingsWithMaxToolRounds,
    completion,
)

PROVIDER_SETTINGS_PATCH = "smarter.apps.backoffice.harness.base.toolkits.registry.smarter_settings"


class TestExtensionPromptIntegration(ExtensionPromptTestBase):
    """Test an LLMClient's extensions in a prompt."""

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
            mock.patch.object(llm_tool_rounds_exhausted, "send") as exhausted,
        ):
            provider.harness(self.user_profile, self.prompt, self.data("Echo twice."))
        self.assertEqual(create.call_count, 3)
        self.assertNotIn("tools", create.call_args_list[-1].kwargs)
        # the last request offers no tools, and says so once.
        exhausted.assert_called_once_with(sender=provider.run_tool_rounds, prompt=self.prompt, tool_rounds=2)

    def test_a_prompt_within_the_tool_rounds_sends_no_exhaustion(self):
        """A prompt whose LLM stops calling tools before the limit is never told that the rounds ran out."""
        extension = self.enable_echo()
        LLMClientExtensions.objects.create(llmclient=self.llmclient, extension=extension)
        provider = self.provider()
        responses = [completion(tool_calls=[self.echo_call(0)]), completion("done")]
        with (
            mock.patch(CREATE_PATCH, side_effect=responses),
            mock.patch.object(llm_tool_rounds_exhausted, "send") as exhausted,
        ):
            provider.harness(self.user_profile, self.prompt, self.data("Echo once."))
        exhausted.assert_not_called()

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
        provider.offer_toolkits([toolkit_loader(EXTENSIONS)])
        self.assertIsNone(provider.toolkit_named(EXTENSIONS))
        provider._prompt = None  # pylint: disable=protected-access
        provider.offer_toolkits([toolkit_loader(EXTENSIONS)])
        self.assertIsNone(provider.toolkit_named(EXTENSIONS))
