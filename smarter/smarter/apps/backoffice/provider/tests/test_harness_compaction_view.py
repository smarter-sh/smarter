"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.view`."""

from unittest import TestCase

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    view,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.records import (
    CompactionRecord,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages import (
    provider_messages,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    note_message,
    role_of,
    with_compaction,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text

from .compaction_threads import SYSTEM_PROMPT, conversation


def record(kept_messages: int, **fields) -> CompactionRecord:
    """Return a compaction's record that keeps the last messages before its note."""
    values = {
        "trigger": "threshold",
        "kept_messages": kept_messages,
        "tokens_before": 1000,
        "tokens_after": 400,
        "context_limit": 2000,
    }
    values.update(fields)
    return CompactionRecord(**values)


def compaction_note(compaction: CompactionRecord):
    """Return the note of a compaction, with its record."""
    return with_compaction(note_message("compacted"), compaction.model_dump(mode="json"))


class TestSummaryMessage(TestCase):
    """The summary is the person's message, which says that it is a record, not a request."""

    def test_the_summary_message(self):
        message = view.summary_message("  the person wants AI 101  ")
        self.assertEqual(role_of(message), OpenAIMessageKeys.USER_MESSAGE_KEY)
        text = content_text(content_of(message))
        self.assertTrue(text.startswith(view.SUMMARY_PREAMBLE))
        self.assertIn("<conversation-summary>\nthe person wants AI 101\n</conversation-summary>", text)


class TestToolResults(TestCase):
    """A cleared result says so, and a shortened one keeps its beginning and its end."""

    def test_cleared_text(self):
        text = view.cleared_result_text("search_courses", 1234)
        self.assertIn("search_courses", text)
        self.assertIn("1234 characters", text)

    def test_a_short_result_is_not_trimmed(self):
        self.assertEqual(view.trimmed_result_text("short", 100), "short")

    def test_a_long_result_keeps_its_ends(self):
        text = "B" * 1000 + "M" * 5000 + "E" * 1000
        trimmed = view.trimmed_result_text(text, 900)
        self.assertTrue(trimmed.startswith("B" * 600))
        self.assertTrue(trimmed.endswith("E" * 300))
        self.assertIn("cleared 6100 characters", trimmed)

    def test_a_tool_name(self):
        thread = conversation(1, result_length=10)
        self.assertEqual(view.tool_name_of(thread[3]), "search_courses")
        self.assertEqual(view.tool_name_of(thread[1]), "a tool")


class TestCompactedView(TestCase):
    """A request sends the system prompt, the summary and the kept messages, as the newest record says."""

    def test_a_conversation_without_a_compaction(self):
        thread = conversation(2)
        self.assertEqual(view.compacted_view(thread), thread)
        self.assertIsNone(view.latest_compaction(thread))

    def test_the_summary_replaces_the_older_messages(self):
        thread = conversation(3, result_length=50)
        # each turn is 4 messages, after the system prompt: keep the last turn.
        thread.append(compaction_note(record(4, summary="SUMMARY")))
        compacted = view.compacted_view(thread)
        self.assertEqual(content_text(content_of(compacted[0])), SYSTEM_PROMPT)
        self.assertIn("SUMMARY", content_text(content_of(compacted[1])))
        self.assertEqual(compacted[2:], thread[9:])

    def test_the_newest_record_counts(self):
        thread = conversation(2)
        thread.append(compaction_note(record(3, summary="OLD")))
        thread.extend(conversation(1)[1:])
        thread.append(compaction_note(record(2, summary="NEW")))
        compacted = view.compacted_view(thread)
        texts = [content_text(content_of(message)) for message in compacted]
        self.assertTrue(any("NEW" in text for text in texts))
        self.assertFalse(any("OLD" in text for text in texts))
        index, latest = view.latest_compaction(thread) or (None, None)
        self.assertEqual(index, len(thread) - 1)
        self.assertEqual(latest.summary if latest else None, "NEW")

    def test_cleared_and_trimmed_results(self):
        thread = conversation(2, result_length=3000)
        thread.append(
            compaction_note(
                record(8, cleared_tool_call_ids=["call_1"], trimmed_tool_call_ids=["call_2"], trim_characters=300)
            )
        )
        compacted = view.compacted_view(thread)
        results = [message for message in compacted if role_of(message) == OpenAIMessageKeys.TOOL_MESSAGE_KEY]
        self.assertIn("Smarter cleared this result of search_courses", content_text(content_of(results[0])))
        self.assertLess(len(content_text(content_of(results[1]))), 600)

    def test_an_invalid_record_is_left_out(self):
        thread = conversation(2)
        thread.append(with_compaction(note_message("compacted"), {"version": "nonsense"}))
        self.assertIsNone(view.latest_compaction(thread))
        self.assertEqual(view.compacted_view(thread), thread)

    def test_a_record_that_keeps_more_than_there_is(self):
        self.assertEqual(view.kept_start(2, record(10)), 0)


class TestProviderMessages(TestCase):
    """Every request applies the newest compaction, and never sends the note or its record."""

    def test_the_request_is_compacted(self):
        thread = conversation(3)
        thread.append(compaction_note(record(2, summary="SUMMARY")))
        messages = provider_messages(thread)
        roles = [role_of(message) for message in messages]
        expected = [
            OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
            OpenAIMessageKeys.USER_MESSAGE_KEY,
            OpenAIMessageKeys.USER_MESSAGE_KEY,
            OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY,
        ]
        self.assertEqual(roles, expected)
        for message in messages:
            self.assertNotIn(OpenAIMessageKeys.SMARTER_COMPACTION_KEY, message)

    def test_max_characters_cuts_the_oldest_turns(self):
        thread = conversation(5, question_length=1000, answer_length=1000)
        messages = provider_messages(thread, max_characters=4500)
        self.assertLess(len(messages), len(thread))
        self.assertEqual(role_of(messages[0]), OpenAIMessageKeys.SYSTEM_MESSAGE_KEY)
