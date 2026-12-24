"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.transcript`."""

from unittest import TestCase

from openai.types.chat import ChatCompletionContentPartImageParam
from openai.types.chat.chat_completion_content_part_image_param import ImageURL

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    transcript,
)
from smarter.lib.openai.messages import system_message, text_part, user_message

from .compaction_threads import conversation, tool_call


class TestEntries(TestCase):
    """Each message becomes labelled entries; system messages and notes become none."""

    def test_a_turn_with_a_tool(self):
        thread = conversation(1, question_length=5, answer_length=5, result_length=5, with_notes=True)
        entries = transcript.transcript_entries(thread)
        self.assertEqual(len(entries), 4)
        self.assertTrue(entries[0].startswith("Person: question 1"))
        self.assertEqual(entries[1], 'Tool call: search_courses({"query": "python"})')
        self.assertTrue(entries[2].startswith("Tool result of search_courses: result 1"))
        self.assertTrue(entries[3].startswith("Assistant: answer 1"))

    def test_a_system_message_is_never_summarized(self):
        self.assertEqual(transcript.message_entries(system_message("rules")), [])

    def test_an_image_is_named(self):
        image = ChatCompletionContentPartImageParam(
            type="image_url", image_url=ImageURL(url="data:image/png;base64,AA")
        )
        entries = transcript.message_entries(user_message([text_part("look"), image]))
        self.assertEqual(entries, ["Person: look\n[image_url]"])
        self.assertEqual(transcript.content_entry_text(None), "")

    def test_a_long_result_is_shortened(self):
        thread = conversation(1, result_length=50_000)
        entries = transcript.transcript_entries(thread)
        self.assertLess(len(entries[2]), transcript.TOOL_RESULT_CHARACTERS + 300)

    def test_an_unreadable_tool_call(self):
        # a raw dict on purpose: no tool call type can hold it.
        self.assertEqual(transcript.tool_call_entry({"nonsense": True}), "Tool call: a tool.")

    def test_long_arguments_are_shortened(self):
        call = tool_call("call_9", arguments='{"q": "' + "x" * 5_000 + '"}')
        self.assertLess(len(transcript.tool_call_entry(call)), 1_400)


class TestChunks(TestCase):
    """A long transcript is cut at entries into chunks that fit."""

    def test_one_chunk_when_it_fits(self):
        self.assertEqual(transcript.transcript_chunks(["a", "b"], 100), ["a\n\nb"])

    def test_chunks_at_entries(self):
        entries = ["a" * 40, "b" * 40, "c" * 40]
        chunks = transcript.transcript_chunks(entries, 90)
        self.assertEqual(chunks, ["a" * 40 + "\n\n" + "b" * 40, "c" * 40])

    def test_an_entry_longer_than_a_chunk_is_shortened(self):
        chunks = transcript.transcript_chunks(["z" * 1_000], 300)
        self.assertEqual(len(chunks), 1)
        self.assertLess(len(chunks[0]), 500)
        self.assertEqual(transcript.transcript_chunks([], 300), [])
