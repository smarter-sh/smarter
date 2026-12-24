"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.budget`."""

from unittest import TestCase

from openai.types.chat import ChatCompletionContentPartImageParam
from openai.types.chat.chat_completion_content_part_image_param import ImageURL

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    budget,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    ContextSize,
    with_context_size,
)
from smarter.lib.openai.messages import assistant_message, text_part, user_message

from .compaction_threads import conversation, tool_call


class TestRequestSize(TestCase):
    """A request's size counts its text, its tool calls and its tools, and its images apart."""

    def test_a_text_message(self):
        size = budget.message_size(user_message("hello"))
        self.assertEqual(size, budget.RequestSize(characters=5 + budget.MESSAGE_OVERHEAD_CHARACTERS))

    def test_an_image_counts_as_an_image_whatever_its_url(self):
        image = ChatCompletionContentPartImageParam(
            type="image_url", image_url=ImageURL(url="data:image/png;base64," + "A" * 50_000)
        )
        size = budget.message_size(user_message([text_part("what is this?"), image]))
        self.assertEqual(size.images, 1)
        self.assertEqual(size.characters, len("what is this?") + budget.MESSAGE_OVERHEAD_CHARACTERS)

    def test_tool_calls_and_tools_count(self):
        calling = assistant_message(None, tool_calls=[tool_call("call_1")])
        self.assertGreater(budget.message_size(calling).characters, budget.MESSAGE_OVERHEAD_CHARACTERS + 20)
        tools = [{"type": "function", "function": {"name": "f", "parameters": {}}}]
        self.assertGreater(budget.tools_size(tools).characters, 20)
        self.assertEqual(budget.tools_size(None), budget.RequestSize())
        messages = [user_message("hi")]
        self.assertEqual(
            budget.request_size(messages, tools), budget.messages_size(messages) + budget.tools_size(tools)
        )

    def test_estimated_tokens_round_up_and_add_images(self):
        size = budget.RequestSize(characters=10, images=2)
        self.assertEqual(budget.estimated_tokens(size, 3.0), 4 + 2 * budget.IMAGE_TOKENS)
        self.assertEqual(budget.characters_for_tokens(100, 3.5), 350)

    def test_as_thread_messages_keeps_the_messages(self):
        messages = [user_message("hi")]
        self.assertEqual(budget.as_thread_messages(messages), messages)


class TestCharactersPerToken(TestCase):
    """The ratio is learned from the newest answer whose request was large enough, within bounds."""

    def thread_with(self, characters: int, prompt_tokens: int):
        thread = conversation(2)
        thread[-1] = with_context_size(thread[-1], ContextSize(characters=characters, prompt_tokens=prompt_tokens))
        return thread

    def test_the_default_without_a_measure(self):
        self.assertEqual(budget.characters_per_token(conversation(2)), budget.DEFAULT_CHARACTERS_PER_TOKEN)

    def test_the_newest_measure(self):
        self.assertAlmostEqual(budget.characters_per_token(self.thread_with(40_000, 10_000)), 4.0)

    def test_a_small_request_teaches_nothing(self):
        thread = self.thread_with(1_000, budget.CALIBRATION_MINIMUM_TOKENS - 1)
        self.assertEqual(budget.characters_per_token(thread), budget.DEFAULT_CHARACTERS_PER_TOKEN)

    def test_the_ratio_is_bounded(self):
        self.assertEqual(budget.characters_per_token(self.thread_with(100_000, 1_000)), 6.0)
        self.assertEqual(budget.characters_per_token(self.thread_with(1_000, 10_000)), 1.0)
