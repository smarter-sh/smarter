"""Test :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.planner`."""

import dataclasses
from unittest import TestCase

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction import (
    planner,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.budget import (
    RequestSize,
    estimated_tokens,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.view import (
    view_of,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    note_message,
    role_of,
    with_compaction,
)
from smarter.lib.openai.enum import OpenAIMessageKeys

from .compaction_threads import conversation

RATIO = 4.0
"""The characters of a token in these tests."""


def settings(**fields) -> planner.CompactionSettings:
    """Return compaction settings: the defaults, with some changed."""
    defaults = planner.CompactionSettings(
        enabled=True,
        threshold=0.8,
        keep_recent_turns=2,
        clear_tool_results=True,
        max_context_tokens=10_000,
    )
    changed = dataclasses.replace(defaults, **fields)
    return changed


def tokens_of(thread, plan: planner.CompactionPlan) -> int:
    """Return the tokens of a request that sends a thread as a plan's record says, with a summary of its budget."""
    kept = plan.record.model_copy(update={"kept_messages": len(thread) - plan.kept_from})
    compacted = view_of(thread, len(thread), kept)
    tokens = estimated_tokens(planner.llm_size(compacted), RATIO)
    return tokens


class TestHelpers(TestCase):
    """The turns, the summary's budget and the sizes that a plan is built from."""

    def test_summary_budget_is_bounded(self):
        self.assertEqual(planner.summary_token_budget(6_000), planner.MINIMUM_SUMMARY_TOKENS)
        # a small limit: a quarter of it.
        self.assertEqual(planner.summary_token_budget(1_000), 250)
        self.assertEqual(planner.summary_token_budget(40_000), 6_000)
        self.assertEqual(planner.summary_token_budget(1_000_000), planner.MAXIMUM_SUMMARY_TOKENS)

    def test_turns_begin_at_the_persons_messages(self):
        thread = conversation(3)
        self.assertEqual(planner.turn_starts(thread, 0), [1, 3, 5])
        self.assertEqual(planner.turn_starts(thread, 2), [3, 5])
        self.assertEqual(planner.recent_turns_start([1, 3, 5], 2, 0), 3)
        self.assertEqual(planner.recent_turns_start([1, 3, 5], 9, 0), 1)
        self.assertEqual(planner.recent_turns_start([], 2, 4), 4)

    def test_notes_are_not_sent(self):
        with_notes = conversation(2, with_notes=True)
        without = conversation(2)
        self.assertEqual(planner.llm_size(with_notes), planner.llm_size(without))


class TestPlanCompaction(TestCase):
    """A plan does as little as it must: nothing, then clear old results, then summarize."""

    def test_nothing_below_the_threshold(self):
        thread = conversation(3)
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        self.assertIsNone(plan)

    def test_clearing_old_results_is_enough(self):
        # 8 turns with 4000-character results: about 8 * 1100 tokens, over 80% of 10,000.
        thread = conversation(8, question_length=50, answer_length=50, result_length=4_000)
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert plan is not None
        self.assertFalse(plan.summarizes)
        self.assertEqual(plan.kept_from, 0)
        self.assertIsNone(plan.record.summary)
        cleared = plan.record.cleared_tool_call_ids
        # the oldest first, and never one of the latest two turns.
        self.assertEqual(cleared[0], "call_1")
        self.assertNotIn("call_7", cleared)
        self.assertNotIn("call_8", cleared)
        self.assertLessEqual(tokens_of(thread, plan), int(10_000 * 0.8 * planner.TARGET_SHARE_OF_THRESHOLD) + 200)
        self.assertLess(plan.record.tokens_after, plan.record.tokens_before)

    def test_no_clearing_when_the_manifest_says_so(self):
        thread = conversation(8, question_length=50, answer_length=50, result_length=4_000)
        plan = planner.plan_compaction(
            thread, None, RequestSize(), 10_000, RATIO, settings(clear_tool_results=False), "threshold"
        )
        assert plan is not None
        self.assertTrue(plan.summarizes)
        self.assertEqual(plan.record.cleared_tool_call_ids, [])

    def test_summarizes_the_older_turns(self):
        thread = conversation(20, question_length=1_000, answer_length=1_000)
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert plan is not None
        self.assertTrue(plan.summarizes)
        self.assertEqual(plan.summarize_from, 0)
        # the kept messages begin at a turn: the person's message.
        self.assertEqual(role_of(thread[plan.kept_from]), OpenAIMessageKeys.USER_MESSAGE_KEY)
        self.assertEqual(plan.summarize_to, plan.kept_from)
        # the latest two turns are kept: 4 messages.
        self.assertEqual(len(thread) - plan.kept_from, 4)
        self.assertEqual(plan.record.summarized_messages, 36)
        self.assertGreater(plan.summary_tokens, 0)

    def test_fewer_turns_are_kept_when_they_are_too_long(self):
        thread = conversation(10, question_length=1_000, answer_length=1_000)
        thread.extend(conversation(2, question_length=8_000, answer_length=8_000)[1:])
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert plan is not None
        self.assertTrue(plan.summarizes)
        self.assertEqual(len(thread) - plan.kept_from, 2)

    def test_an_oversized_recent_result_is_shortened(self):
        thread = conversation(1, result_length=40_000)
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert plan is not None
        self.assertFalse(plan.summarizes)
        self.assertEqual(plan.record.trimmed_tool_call_ids, ["call_1"])
        self.assertEqual(plan.record.trim_characters, 4_000)

    def test_one_turn_that_nothing_shortens(self):
        thread = conversation(1, question_length=60_000)
        plan = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        self.assertIsNone(plan)

    def test_an_overflow_compacts_below_the_threshold(self):
        thread = conversation(6, question_length=500, answer_length=500)
        self.assertIsNone(planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold"))
        plan = planner.plan_compaction(thread, None, RequestSize(), 1_500, RATIO, settings(), "overflow")
        assert plan is not None
        self.assertEqual(plan.record.trigger, "overflow")
        self.assertTrue(plan.summarizes)

    def test_the_tools_count(self):
        thread = conversation(6, question_length=500, answer_length=500)
        overhead = RequestSize(characters=40_000)
        plan = planner.plan_compaction(thread, None, overhead, 10_000, RATIO, settings(), "threshold")
        self.assertIsNotNone(plan)

    def test_a_later_compaction_builds_on_the_previous_one(self):
        thread = conversation(20, question_length=1_000, answer_length=1_000)
        first = planner.plan_compaction(thread, None, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert first is not None
        record = first.record.model_copy(update={"summary": "FIRST", "kept_messages": len(thread) - first.kept_from})
        note_index = len(thread)
        thread.append(with_compaction(note_message("compacted"), record.model_dump(mode="json")))
        thread.extend(conversation(20, question_length=1_000, answer_length=1_000)[1:])
        previous = (note_index, record)
        second = planner.plan_compaction(thread, previous, RequestSize(), 10_000, RATIO, settings(), "threshold")
        assert second is not None
        self.assertTrue(second.summarizes)
        self.assertEqual(second.summarize_from, first.kept_from)
        self.assertEqual(second.record.summary, "FIRST")
        self.assertGreater(second.record.summarized_messages, first.record.summarized_messages)
