"""
Test :mod:`smarter.apps.backoffice.harness.base.compaction.mixin`.

A real :class:`~smarter.apps.backoffice.harness.harness.SmarterHarness` runs its
compactions against a fake provider api, whose answers each test lists: completions, and the errors with which a
provider rejects a request as too long, or fails.
"""

from copy import deepcopy
from typing import Optional, Union
from unittest.mock import MagicMock, PropertyMock, patch

from openai.types.chat.chat_completion import ChatCompletion
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.harness.base.compaction import (
    mixin,
    window,
)
from smarter.apps.backoffice.harness.base.compaction.planner import (
    CompactionSettings,
)
from smarter.apps.backoffice.harness.base.compaction.records import (
    CompactionRecord,
)
from smarter.apps.backoffice.harness.base.compaction.view import (
    compaction_record_of,
)
from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    ProviderRejection,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    context_size_of,
    role_of,
)
from smarter.apps.backoffice.provider.tests.base_classes import (
    TestProviderQueuedTasksMixin,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.compaction import (
    SAMLLMClientSpecConfigCompaction,
)
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, reply
from smarter.lib.unittest.base_classes import SmarterTestBase

from .compaction_threads import conversation


class TooLongError(Exception):
    """A provider's rejection of a request that is longer than the model's window."""

    def __init__(self, context_window: Optional[int] = None):
        super().__init__("prompt is too long")
        self.context_window = context_window


class ProviderDownError(Exception):
    """A provider's failure, which is no rejection for length."""


def completion(text: str, prompt_tokens: int = 1_000, completion_tokens: int = 100) -> ChatCompletion:
    """Return a provider's answer, with its tokens."""
    answer = reply([text], completion_id=f"chatcmpl-{text[:8]}", model="gpt-test")
    usage = CompletionUsage(
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, total_tokens=prompt_tokens + completion_tokens
    )
    counted = answer.model_copy(update={"usage": usage})
    return counted


class FakeApi:
    """A provider api that gives the answers that a test lists, in order, and keeps every request."""

    def __init__(self, answers: list[Union[ChatCompletion, Exception]]):
        self.answers = list(answers)
        self.requests: list[dict] = []

    def complete(self, completions_kwargs):
        self.requests.append(deepcopy(completions_kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def rejection_of(self, error: BaseException) -> Optional[ProviderRejection]:
        if isinstance(error, TooLongError):
            return ProviderRejection(
                status_code=400,
                message=str(error),
                exceeds_context_window=True,
                context_window=error.context_window,
            )
        if isinstance(error, ProviderDownError):
            return ProviderRejection(status_code=503, message="the provider is down")
        return None


class CompactionTestBase(TestProviderQueuedTasksMixin):
    """A harness whose LLMClient's budget is 10,000 tokens, which a test gives a thread and a fake api."""

    def setUp(self):
        super().setUp()
        window.LEARNED_CONTEXT_WINDOWS.clear()
        self.addCleanup(window.LEARNED_CONTEXT_WINDOWS.clear)
        self.harness = SmarterHarness.__new__(SmarterHarness)
        self.harness._base_url = "https://api.example.com/v1/"
        self.harness._api_key = None
        provider = MagicMock(pk=987_654)
        provider.name = "fake"
        self.harness._provider = provider
        self.harness._provider_name = "fake"
        self.harness._smarter_api_key = None
        self.harness.model = "gpt-test"
        self.harness.tools = None
        self.harness.max_completion_tokens = 1_000
        self.harness.temperature = 0.5
        self.prompt = MagicMock(pk=11)
        self.settings = SAMLLMClientSpecConfigCompaction(maxContextTokens=10_000)
        self.prompt.llmclient.compaction_settings.side_effect = lambda: self.settings
        self.harness._prompt = self.prompt
        for name in ("save_thread_changes", "warn_about_llmclient_settings"):
            patcher = patch.object(SmarterHarness, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        charge = patch.object(SmarterHarness, "_create_charge_by_type")
        self.create_charge: MagicMock = charge.start()
        self.addCleanup(charge.stop)
        billed = patch.object(SmarterHarness, "billed_user_profile", new_callable=PropertyMock, return_value=None)
        billed.start()
        self.addCleanup(billed.stop)
        journal = patch.object(mixin, "journal_model_call", return_value="journal-key")
        self.journal = journal.start()
        self.addCleanup(journal.stop)

    def use(self, thread: list[SmarterThreadMessage], answers: list[Union[ChatCompletion, Exception]]) -> FakeApi:
        """Give the harness a thread, and an api with answers."""
        self.harness._messages = thread
        api = FakeApi(answers)
        patcher = patch.object(SmarterHarness, "provider_api", new_callable=PropertyMock, return_value=api)
        patcher.start()
        self.addCleanup(patcher.stop)
        return api

    def records(self) -> list[CompactionRecord]:
        """Return the records of the thread's compactions."""
        found = []
        for message in self.harness.messages or []:
            record = compaction_record_of(message)
            if record is not None:
                found.append(record)
        return found


class TestCompactContext(CompactionTestBase):
    """A prompt compacts its conversation before a request would pass the threshold."""

    def test_a_short_conversation_is_not_compacted(self):
        api = self.use(conversation(3), [])
        self.assertFalse(self.harness.compact_context_if_needed())
        self.assertEqual(api.requests, [])
        self.assertEqual(self.records(), [])

    def test_a_long_conversation_is_summarized(self):
        api = self.use(conversation(20, 1_000, 1_000), [completion("## Goals and requests\n- AI 101", 6_000, 300)])
        with patch.object(mixin.llm_context_compacted, "send") as compacted:
            self.assertTrue(self.harness.compact_context_if_needed())
        # the summary's request: the instructions and the transcript, no tools, no temperature.
        request = api.requests[0]
        self.assertEqual(request[_InternalKeys.MODEL_KEY], "gpt-test")
        self.assertNotIn(_InternalKeys.TOOLS_KEY, request)
        self.assertNotIn(_InternalKeys.TEMPERATURE_KEY, request)
        self.assertIn("question 1 ", content_text(content_of(request[_InternalKeys.MESSAGES_KEY][1])))
        # the note, with its record.
        records = self.records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record.summary, "## Goals and requests\n- AI 101")
        self.assertEqual(record.model, "gpt-test")
        self.assertEqual(record.kept_messages, 4)
        self.assertEqual(record.usage.total_tokens if record.usage else None, 6_300)
        note = (self.harness.messages or [])[-1]
        self.assertIn("summarized 36 earlier messages", content_text(content_of(note)))
        # the requests send the summary, and the latest two turns.
        sent = self.harness.openai_messages
        self.assertEqual(len(sent), 6)
        self.assertIn("AI 101", content_text(content_of(sent[1])))
        # charged and journaled as a compaction.
        args, kwargs = self.create_charge.call_args
        self.assertEqual(args[1], ChargeTypes.COMPACTION.value)
        self.assertEqual(kwargs["usage"].total_tokens, 6_300)
        self.assertEqual(self.journal.call_args.kwargs["request"]["purpose"], "compaction")
        self.assertEqual(compacted.call_args.kwargs["summarized_messages"], 36)

    def test_the_manifests_model_and_instructions(self):
        self.settings = SAMLLMClientSpecConfigCompaction(
            maxContextTokens=10_000, model="gpt-small", instructions="Keep every course code."
        )
        api = self.use(conversation(20, 1_000, 1_000), [completion("summary")])
        self.assertTrue(self.harness.compact_context_if_needed())
        self.assertEqual(api.requests[0][_InternalKeys.MODEL_KEY], "gpt-small")
        instructions = content_text(content_of(api.requests[0][_InternalKeys.MESSAGES_KEY][0]))
        self.assertIn("Keep every course code.", instructions)
        self.assertEqual(self.records()[0].model, "gpt-small")

    def test_a_failed_summary_model_is_replaced_by_the_llmclients_own(self):
        self.settings = SAMLLMClientSpecConfigCompaction(maxContextTokens=10_000, model="gpt-retired")
        api = self.use(conversation(20, 1_000, 1_000), [ProviderDownError(), completion("summary")])
        self.assertTrue(self.harness.compact_context_if_needed())
        self.assertEqual(api.requests[0][_InternalKeys.MODEL_KEY], "gpt-retired")
        self.assertEqual(api.requests[1][_InternalKeys.MODEL_KEY], "gpt-test")
        self.assertEqual(self.records()[0].model, "gpt-test")

    def test_a_later_compaction_updates_the_summary(self):
        thread = conversation(20, 1_000, 1_000)
        api = self.use(thread, [completion("FIRST"), completion("SECOND")])
        self.assertTrue(self.harness.compact_context_if_needed())
        thread.extend(conversation(20, 1_000, 1_000)[1:])
        self.assertTrue(self.harness.compact_context_if_needed())
        second_request = content_text(content_of(api.requests[1][_InternalKeys.MESSAGES_KEY][1]))
        self.assertIn("<summary>\nFIRST\n</summary>", second_request)
        records = self.records()
        self.assertEqual(records[-1].summary, "SECOND")
        self.assertGreater(records[-1].summarized_messages, records[0].summarized_messages)
        sent = self.harness.openai_messages
        self.assertIn("SECOND", content_text(content_of(sent[1])))
        self.assertFalse(any("FIRST" in content_text(content_of(message)) for message in sent))

    def test_old_tool_results_are_cleared_without_a_summary(self):
        api = self.use(conversation(8, 50, 50, result_length=4_000), [])
        self.assertTrue(self.harness.compact_context_if_needed())
        self.assertEqual(api.requests, [])
        record = self.records()[0]
        self.assertIsNone(record.summary)
        self.assertIn("call_1", record.cleared_tool_call_ids)
        self.create_charge.assert_not_called()

    def test_compaction_turned_off(self):
        self.settings = SAMLLMClientSpecConfigCompaction(enabled=False, maxContextTokens=10_000)
        self.use(conversation(20, 1_000, 1_000), [])
        self.assertFalse(self.harness.compact_context_if_needed())
        # the oldest turns are cut instead.
        self.assertLess(len(self.harness.openai_messages), 41)

    def test_a_failed_summary_cuts_the_oldest_turns_and_is_not_tried_again(self):
        api = self.use(conversation(20, 1_000, 1_000), [ProviderDownError()])
        with patch.object(mixin.llm_context_compaction_failed, "send") as failed:
            self.assertFalse(self.harness.compact_context_if_needed())
        self.assertIn("the provider is down", failed.call_args.kwargs["error"])
        self.assertFalse(self.harness.compact_context_if_needed())
        self.assertEqual(len(api.requests), 1)
        self.assertEqual(self.records(), [])

    def test_an_empty_summary_fails(self):
        self.use(conversation(20, 1_000, 1_000), [completion("   ")])
        self.assertFalse(self.harness.compact_context_if_needed())

    def test_a_chunk_too_long_for_the_model_is_summarized_in_halves(self):
        api = self.use(conversation(20, 1_000, 1_000), [TooLongError(), completion("PART ONE"), completion("PART TWO")])
        self.assertTrue(self.harness.compact_context_if_needed())
        self.assertEqual(len(api.requests), 3)
        third = content_text(content_of(api.requests[2][_InternalKeys.MESSAGES_KEY][1]))
        self.assertIn("<summary>\nPART ONE\n</summary>", third)
        self.assertEqual(self.records()[0].summary, "PART TWO")

    def test_any_other_error_fails_the_summary_alone(self):
        self.use(conversation(20, 1_000, 1_000), [ValueError("a bug")])
        with patch.object(mixin.llm_context_compaction_failed, "send") as failed:
            self.assertFalse(self.harness.compact_context_if_needed())
        self.assertIn("ValueError", failed.call_args.kwargs["error"])

    def test_without_a_prompt_the_defaults_apply(self):
        self.harness._prompt = None
        settings = self.harness.compaction_settings()
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.keep_recent_turns, 2)

    def test_the_defaults_are_the_manifests(self):
        """The harness doesn't import the manifest's model, so its defaults are declared twice."""
        defaults = CompactionSettings(max_context_tokens=10_000)
        manifest = SAMLLMClientSpecConfigCompaction()
        self.assertEqual(defaults.enabled, manifest.enabled)
        self.assertEqual(defaults.threshold, manifest.threshold)
        self.assertEqual(defaults.keep_recent_turns, manifest.keepRecentTurns)
        self.assertEqual(defaults.clear_tool_results, manifest.clearToolResults)
        self.assertEqual(defaults.model, manifest.model)
        self.assertEqual(defaults.instructions, manifest.instructions)

    def test_the_history_limit_is_the_budget_in_characters(self):
        self.use(conversation(1), [])
        # 10,000 tokens, at the default 3 characters a token.
        self.assertEqual(self.harness.history_character_limit(), 30_000)


class TestContextOverflow(CompactionTestBase):
    """A request that the model rejects as too long is compacted and sent again."""

    def test_the_request_is_compacted_and_sent_again(self):
        api = self.use(
            conversation(4, 300, 300), [TooLongError(2_000), completion("SUMMARY"), completion("the answer")]
        )
        kwargs = self.harness.compactable(
            {_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: self.harness.openai_messages}
        )
        response = self.harness.create_completion(kwargs)
        self.assertEqual(content_text(response.choices[0].message.content), "the answer")
        self.assertEqual(len(api.requests), 3)
        resent = api.requests[2][_InternalKeys.MESSAGES_KEY]
        self.assertIn("SUMMARY", content_text(content_of(resent[1])))
        self.assertEqual(self.records()[0].trigger, "overflow")
        # the window is learned, for this process and the model's row.
        self.assertEqual(window.learned_context_window("fake", "gpt-test"), 2_000)
        self.provider_tasks["save_learned_context_window"].delay.assert_called_once()

    def test_a_rejection_without_a_window_shrinks_the_limit(self):
        self.use(conversation(4, 300, 300), [TooLongError(None), completion("SUMMARY"), completion("the answer")])
        kwargs = self.harness.compactable(
            {_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: self.harness.openai_messages}
        )
        self.harness.create_completion(kwargs)
        self.assertIsNotNone(self.harness._overflow_limit)
        self.assertLess(self.harness.context_token_limit(), 10_000)

    def test_another_request_is_not_compacted(self):
        """E.g.

        an Interview's, whose messages are its own.
        """
        self.use(conversation(4, 300, 300), [TooLongError(2_000)])
        self.harness.compactable({})
        with self.assertRaises(TooLongError):
            self.harness.create_completion({_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: []})

    def test_a_side_by_side_request_is_not_compacted(self):
        api = FakeApi([TooLongError(2_000)])
        self.use(conversation(4, 300, 300), [])
        kwargs = self.harness.compactable({_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: []})
        with self.assertRaises(TooLongError):
            self.harness.create_completion(kwargs, provider_api=api)  # type: ignore[arg-type]

    def test_a_conversation_that_cant_shrink_further_is_rejected(self):
        answers: list[Union[ChatCompletion, Exception]] = [
            TooLongError(2_000),
            completion("SUMMARY"),
            TooLongError(2_000),
        ]
        api = self.use(conversation(4, 300, 300), answers)
        kwargs = self.harness.compactable(
            {_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: self.harness.openai_messages}
        )
        with self.assertRaises(TooLongError):
            self.harness.create_completion(kwargs)
        # the first rejection compacts to the latest turn; the second finds nothing more to summarize.
        self.assertEqual(len(api.requests), 3)
        self.assertEqual(len(self.records()), 1)

    def test_recoveries_are_limited(self):
        self.use(conversation(12, 300, 300), [])
        kwargs = self.harness.compactable({_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: []})
        self.harness._overflow_recoveries = mixin.MAX_OVERFLOW_RECOVERIES
        rejection = ProviderRejection(status_code=400, message="too long", exceeds_context_window=True)
        self.assertFalse(self.harness.recover_from_context_overflow(rejection, kwargs))
        self.assertEqual(self.records(), [])

    def test_a_rejection_that_isnt_for_length(self):
        rejection = ProviderRejection(status_code=400, message="bad temperature")
        self.assertFalse(self.harness.recover_from_context_overflow(rejection, {}))


class TestMeasuredContext(CompactionTestBase):
    """Each answer keeps the size of its request, from which the next requests learn the ratio."""

    def test_the_answer_keeps_its_requests_size(self):
        self.use(conversation(2), [completion("the answer", prompt_tokens=777)])
        kwargs = {_InternalKeys.MODEL_KEY: "gpt-test", _InternalKeys.MESSAGES_KEY: self.harness.openai_messages}
        response = self.harness.create_completion(kwargs)
        self.harness.append_openai_response(response)
        answer = (self.harness.messages or [])[-1]
        self.assertEqual(role_of(answer), OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY)
        size = context_size_of(answer)
        assert size is not None
        self.assertEqual(size.prompt_tokens, 777)
        self.assertGreater(size.characters, 0)

    def test_an_answer_that_smarter_wrote_keeps_none(self):
        self.use(conversation(2), [])
        message = self.harness.with_measured_context(conversation(1)[-1], completion("local"))
        self.assertIsNone(context_size_of(message))


class TestNoteText(SmarterTestBase):
    """The note says what the compaction did, in words."""

    def test_the_note(self):
        record = CompactionRecord(
            trigger="overflow",
            kept_messages=4,
            summary="s",
            summarized_messages=10,
            cleared_tool_call_ids=["a"],
            trimmed_tool_call_ids=["b"],
            tokens_before=9_000,
            tokens_after=3_000,
            context_limit=10_000,
            model="gpt-test",
        )
        text = mixin.compaction_note_text(record, 10)
        self.assertIn("about 9000 tokens to 3000, of a limit of 10000", text)
        self.assertIn("gpt-test summarized 10 earlier messages", text)
        self.assertIn("1 old tool results cleared", text)
        self.assertIn("1 long tool results shortened", text)
        self.assertIn("rejected the request as too long", text)

    def test_halves(self):
        self.assertEqual(mixin.halves("one"), ["one"])
        self.assertEqual(mixin.halves("aaaa\n\nbbbb\n\ncccc"), ["aaaa", "bbbb\n\ncccc"])
