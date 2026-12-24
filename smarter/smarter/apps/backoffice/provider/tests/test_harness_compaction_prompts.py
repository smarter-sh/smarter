"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.prompts`."""

from unittest import TestCase

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    prompts,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text


class TestSummaryRequest(TestCase):
    """The summarizer gets fixed instructions, the owner's, and the transcript as data."""

    def test_the_first_summary(self):
        messages = prompts.summary_request_messages("Person: hi", None, 1_000, None)
        self.assertEqual(role_of(messages[0]), OpenAIMessageKeys.SYSTEM_MESSAGE_KEY)
        self.assertEqual(role_of(messages[1]), OpenAIMessageKeys.USER_MESSAGE_KEY)
        instructions = content_text(content_of(messages[0]))
        self.assertIn("## Facts and details", instructions)
        self.assertIn("at most 600 words", instructions)
        request = content_text(content_of(messages[1]))
        self.assertIn("<conversation>\nPerson: hi\n</conversation>", request)
        self.assertNotIn("<summary>", request)

    def test_an_updated_summary(self):
        messages = prompts.summary_request_messages("Person: and AI 102?", " AI 101 ", 1_000, None)
        request = content_text(content_of(messages[1]))
        self.assertIn("<summary>\nAI 101\n</summary>", request)
        self.assertIn("Update it", request)

    def test_the_owners_instructions(self):
        instructions = prompts.summary_instructions(1_000, " Keep every course code. ")
        self.assertTrue(instructions.endswith("The LLMClient's owner also asks: Keep every course code."))

    def test_braces_in_the_transcript_are_text(self):
        messages = prompts.summary_request_messages('Tool result: {"a": "{b}"}', "{x}", 1_000, None)
        request = content_text(content_of(messages[1]))
        self.assertIn('{"a": "{b}"}', request)
        self.assertIn("{x}", request)
