"""
Compact a prompt's conversation before a request would pass its limit, and after a model rejects one as too long.

:class:`CompactionMixin` carries out the
:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.planner`'s plans for every
request that a prompt sends to its own Provider: the first (:meth:`~.requests.RequestsMixin.prep_first_request`) and
each tool round's (:meth:`~.requests.RequestsMixin.prep_second_request`). When a plan summarizes, the LLM writes the
summary, through the prompt's Provider, with the LLMClient's ``compaction.model`` or its own; the summary is charged to
the LLMClient as a ``compaction`` charge, journaled without its text, and a note with the compaction's record is added
to the thread, which every later request reads
(:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.view`).

A summary that fails, e.g. because the provider rejects its request, is never the prompt's failure: the request is
sent anyway, cut to its limit by its oldest turns, as Smarter did before it compacted, and
``llm_context_compaction_failed`` says so. The prompt doesn't try to summarize again until its next message.

A model that rejects a request as longer than its window teaches the harness the window, when its message names it
(:mod:`.window`); the harness compacts the conversation to it, and sends the request again, at most
:data:`MAX_OVERFLOW_RECOVERIES` times in a prompt.
"""

from collections import deque
from dataclasses import dataclass, replace
from typing import Optional

from openai.types.chat.chat_completion import ChatCompletion
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api import (
    ProviderRejection,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    MARKDOWN_SYSTEM_PROMPT,
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.request_response.requests import (
    RequestsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    ContextSize,
    SmarterThreadMessage,
    note_message,
    with_compaction,
    with_context_size,
)
from smarter.apps.backoffice.provider.signals import (
    llm_context_compacted,
    llm_context_compaction_failed,
)
from smarter.apps.core.account.billing.model_calls import (
    journal_model_call,
    token_usage_document,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.journal.enum import SmarterJournalThings
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.openai.messages import content_text
from smarter.lib.openai.model_quirks import apply_model_quirks
from smarter.lib.typing import SmarterDictType

from .budget import (
    RequestSize,
    as_thread_messages,
    characters_for_tokens,
    characters_per_token,
    estimated_tokens,
    message_size,
    request_size,
    tools_size,
)
from .planner import (
    CompactionPlan,
    CompactionSettings,
    plan_compaction,
)
from .prompts import summary_request_messages
from .records import CompactionRecord, CompactionTrigger, CompactionUsage
from .transcript import transcript_chunks, transcript_entries
from .view import latest_compaction, summary_message
from .window import context_window, learn_context_window, request_token_limit

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

MAX_OVERFLOW_RECOVERIES = 2
"""The most times that one prompt compacts its conversation and sends a request again after a model rejected it."""

OVERFLOW_SHARE = 0.7
"""The share of a rejected request's tokens that a prompt takes as its limit, when the rejection doesn't name one."""

SUMMARY_PROMPT_TOKENS = 1_500
"""About the tokens of the summarizer's instructions, which its request sends with each chunk of the transcript."""

SUMMARY_REASONING_SHARE = 1.0
"""The tokens that a summary's request lets a reasoning model think, as a share of the summary's own."""

MINIMUM_CHUNK_CHARACTERS = 4_000
"""The fewest characters of a transcript's chunk: a model whose window is smaller can't summarize anything."""

OVERFLOW_FAILURE = "the summary's request was longer than the model's context window"
"""The message of a :class:`SummaryError` for a request that the model rejected as too long."""


class SummaryError(Exception):
    """The LLM didn't write a summary: its provider rejected the request, or it answered nothing."""


@dataclass(frozen=True)
class Summary:
    """
    A summary that the LLM wrote, and what it cost.

    :param text: The summary.
    :param model: The model that wrote it.
    :param usage: The tokens of its requests, together.
    """

    text: str
    model: str
    usage: CompletionUsage


def added_usage(total: Optional[CompletionUsage], usage: Optional[CompletionUsage]) -> CompletionUsage:
    """
    Return the tokens of two model calls together.

    :param total: The tokens so far, or None for none.
    :param usage: The tokens of one more call, or None for none.
    :returns: The sum.
    """
    prompt_tokens = 0
    completion_tokens = 0
    for counts in (total, usage):
        if counts is None:
            continue
        prompt_tokens += counts.prompt_tokens
        completion_tokens += counts.completion_tokens
    summed = CompletionUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )
    return summed


def halves(chunk: str) -> list[str]:
    """
    Return a transcript's chunk cut in two, at the entry nearest its middle.

    :param chunk: The chunk.
    :returns: Its two halves, or the chunk alone when it is a single entry.
    """
    middle = len(chunk) // 2
    # rfind() returns the place of the last entry separator before the middle, or -1 if there is none.
    cut = chunk.rfind("\n\n", 0, middle)
    if cut <= 0:
        cut = chunk.find("\n\n", middle)
    if cut <= 0:
        return [chunk]
    first = chunk[:cut]
    second = chunk[cut:].lstrip("\n")
    return [first, second]


def compaction_note_text(record: CompactionRecord, summarized_now: int) -> str:
    """
    Return the note that says, in words, what a compaction did.

    :param record: The compaction's record.
    :param summarized_now: How many messages this compaction summarized, which the summary adds to.
    :returns: The note, e.g. "Smarter compacted this conversation ...".
    """
    sentences = [
        "Smarter compacted this conversation to keep it within what the model reads at once: about "
        f"{record.tokens_before} tokens to {record.tokens_after}, of a limit of {record.context_limit}."
    ]
    if summarized_now:
        sentences.append(
            f"{record.model} summarized {summarized_now} earlier messages, and the requests send the summary in "
            "their place."
        )
    if record.cleared_tool_call_ids:
        sentences.append(f"The requests send {len(record.cleared_tool_call_ids)} old tool results cleared.")
    if record.trimmed_tool_call_ids:
        sentences.append(f"They send {len(record.trimmed_tool_call_ids)} long tool results shortened.")
    if record.trigger == "overflow":
        sentences.append("The model had rejected the request as too long, and it was sent again.")
    sentences.append("The conversation's history keeps every message.")
    text = " ".join(sentences)
    return text


class CompactionMixin(RequestsMixin):
    """
    Keep each request of a prompt within its model's context window and its LLMClient's budget of tokens.

    See :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`.
    """

    _compaction_failed: bool = False
    """Whether a summary failed in this prompt, which then doesn't try another."""

    _overflow_recoveries: int = 0
    """How many times this prompt compacted its conversation after a model rejected a request as too long."""

    _overflow_limit: Optional[int] = None
    """The limit that a rejection that named no window taught this prompt, in tokens, or None."""

    _measured_request: Optional[tuple[str, RequestSize]] = None
    """The id of the newest response to a request of the prompt's own Provider, and that request's size."""

    _compactable_request: Optional[SmarterDictType] = None
    """The request whose messages are the conversation's, which a compaction may replace, as :meth:`compactable` set it."""

    # ------------------------------------------------------------------------------------------------------------------
    # settings and limits
    # ------------------------------------------------------------------------------------------------------------------

    def compaction_settings(self) -> CompactionSettings:
        """
        Return the settings of the LLMClient's compactions: its manifest's ``spec.config.compaction``, or the defaults.

        :returns: The settings. Without a prompt, or without the block, compaction is on, with the defaults and the
            platform's ``SMARTER_LLM_MAX_CONTEXT_TOKENS``.
        """
        # imported here, because the llmclient app's models import the provider app's.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.compaction import (
            SAMLLMClientSpecConfigCompaction,
        )

        manifest_settings: Optional[SAMLLMClientSpecConfigCompaction] = None
        if self.prompt is not None:
            manifest_settings = self.prompt.llmclient.compaction_settings()
        if manifest_settings is None:
            manifest_settings = SAMLLMClientSpecConfigCompaction()
        max_context_tokens = manifest_settings.maxContextTokens or smarter_settings.llm_max_context_tokens
        settings = CompactionSettings(
            enabled=manifest_settings.enabled,
            threshold=manifest_settings.threshold,
            keep_recent_turns=manifest_settings.keepRecentTurns,
            clear_tool_results=manifest_settings.clearToolResults,
            max_context_tokens=max_context_tokens,
            model=manifest_settings.model,
            instructions=manifest_settings.instructions,
        )
        return settings

    def model_context_window(self, model: str) -> int:
        """
        Return the context window of one of the prompt's Provider's models.

        :param model: The model's name.
        :returns: The window, in tokens. See :func:`~.window.context_window`.
        """
        provider_id = self.provider.pk if self.provider is not None else None
        window = context_window(provider_id, self.provider_name, model)
        return window

    def context_token_limit(self, settings: Optional[CompactionSettings] = None) -> int:
        """
        Return the most tokens that a request of the prompt may send: the model's window less its answer, the budget.

        :param settings: The compaction's settings, or None to read them.
        :returns: The limit. See :func:`~.window.request_token_limit`.
        """
        if settings is None:
            settings = self.compaction_settings()
        window = self.model_context_window(str(self.model))
        limit = request_token_limit(window, self.max_completion_tokens, settings.max_context_tokens)
        if self._overflow_limit is not None:
            limit = min(limit, self._overflow_limit)
        return limit

    def history_character_limit(self) -> int:
        """
        Return the most characters of the conversation that a request sends: its limit of tokens, in characters.

        A compacted conversation is within it. It cuts the oldest turns of a conversation that isn't compacted,
        e.g. an LLMClient's whose ``compaction.enabled`` is false, or one whose summary failed.

        :returns: The characters, less the tools' definitions, which the request sends too.
        """
        ratio = characters_per_token(self.messages or [])
        limit = self.context_token_limit()
        characters = characters_for_tokens(limit, ratio) - tools_size(self.tools).characters
        characters = max(characters, characters_for_tokens(limit // 2, ratio))
        return characters

    def request_overhead(self) -> RequestSize:
        """
        Return the size of what a request sends beyond the conversation's messages.

        :returns: The size of its tools' definitions, and of what the system prompt gets for this request alone:
            the Markdown instructions, and the visitor's profile and facts.
        """
        characters = len(MARKDOWN_SYSTEM_PROMPT)
        for addition in (self.visitor_profile_summary(), self.visitor_memories_summary()):
            if addition is not None:
                characters += len(addition)
        overhead = RequestSize(characters=characters) + tools_size(self.tools)
        return overhead

    # ------------------------------------------------------------------------------------------------------------------
    # compaction
    # ------------------------------------------------------------------------------------------------------------------

    def compact_context_if_needed(self, trigger: CompactionTrigger = "threshold") -> bool:
        """
        Compact the conversation, if its next request would pass its threshold, or the model rejected it as too long.

        :param trigger: ``threshold`` before a request, or ``overflow`` after the model rejected one, which compacts
            the conversation whatever its estimated size.
        :returns: True if a compaction's note was added to the thread, which every later request reads.
        """
        thread = self.messages
        if not isinstance(thread, list) or not thread:
            return False
        settings = self.compaction_settings()
        if not settings.enabled:
            return False
        if self._compaction_failed and trigger == "threshold":
            return False
        limit = self.context_token_limit(settings)
        ratio = characters_per_token(thread)
        previous = latest_compaction(thread)
        plan = plan_compaction(thread, previous, self.request_overhead(), limit, ratio, settings, trigger)
        if plan is None:
            return False
        record = plan.record
        summarized_now = 0
        if plan.summarizes:
            summary = self.write_summary(thread, plan, settings, ratio)
            if summary is None:
                return False
            usage = CompactionUsage(
                prompt_tokens=summary.usage.prompt_tokens,
                completion_tokens=summary.usage.completion_tokens,
                total_tokens=summary.usage.total_tokens,
            )
            summary_text = summary.text or None
            # the plan reserved the summary's most tokens; the written summary is usually shorter.
            tokens_after = record.tokens_after - plan.summary_tokens
            if summary_text is not None:
                tokens_after += estimated_tokens(message_size(summary_message(summary_text)), ratio)
            record = record.model_copy(
                update={"summary": summary_text, "model": summary.model, "usage": usage, "tokens_after": tokens_after}
            )
            summarized_now = record.summarized_messages
            if previous is not None:
                summarized_now -= previous[1].summarized_messages
            if summary.usage.total_tokens > 0:
                self.charge_summary(summary, summarized_now)
        # the note is added at the thread's end, so the kept messages are counted back from there.
        record = record.model_copy(update={"kept_messages": len(thread) - plan.kept_from})
        note = with_compaction(
            note_message(compaction_note_text(record, summarized_now)), record.model_dump(mode="json")
        )
        self.append_message(note)
        llm_context_compacted.send(
            sender=self.compact_context_if_needed,
            provider_name=self.provider_name,
            model=str(self.model),
            prompt_id=self.prompt_id_or_none(),
            trigger=trigger,
            tokens_before=record.tokens_before,
            tokens_after=record.tokens_after,
            summarized_messages=record.summarized_messages,
            cleared_results=len(record.cleared_tool_call_ids),
        )
        return True

    def write_summary(
        self,
        thread: list[SmarterThreadMessage],
        plan: CompactionPlan,
        settings: CompactionSettings,
        ratio: float,
    ) -> Optional[Summary]:
        """
        Have the LLM summarize the messages that a plan summarizes, with the previous summary.

        A transcript longer than the summarizing model reads at once is summarized in chunks, one after the other,
        each with the summary so far.
        When the LLMClient's ``compaction.model`` fails, for any reason but the request's length, its own model writes
        the summary instead.

        :param thread: The conversation's messages.
        :param plan: The plan.
        :param settings: The compaction's settings.
        :param ratio: The characters of a token.
        :returns: The summary, or None when it failed, which ``llm_context_compaction_failed`` reports. Its text is
            the previous summary, or empty, when the messages hold nothing to summarize, e.g. only Smarter's notes.
        """
        model = settings.model or str(self.model)
        entries = transcript_entries(thread[plan.summarize_from : plan.summarize_to])
        previous_summary = plan.record.summary
        if not entries:
            unchanged = Summary(text=previous_summary or "", model=model, usage=added_usage(None, None))
            return unchanged
        window = self.model_context_window(model)
        previous_tokens = estimated_tokens(RequestSize(characters=len(previous_summary or "")), ratio)
        # the window, less the summary's answer and its reasoning, the instructions and the previous summary.
        room = window - plan.summary_tokens * 2 - SUMMARY_PROMPT_TOKENS - previous_tokens
        chunk_characters = max(characters_for_tokens(room, ratio), MINIMUM_CHUNK_CHARACTERS)
        chunks = transcript_chunks(entries, chunk_characters)
        try:
            summary = self.summarize_chunks(chunks, previous_summary, plan.summary_tokens, model, settings)
        except SummaryError as e:
            own_model = str(self.model)
            if model != own_model and str(e) != OVERFLOW_FAILURE:
                # the manifest's compaction.model failed, e.g. a model that its provider retired: the LLMClient's own
                # model, which just answered this conversation, writes the summary instead.
                logger.warning(
                    "model %s didn't summarize prompt %s, so %s does: %s", model, self.prompt_id_or_none(), own_model, e
                )
                own_settings = replace(settings, model=None)
                return self.write_summary(thread, plan, own_settings, ratio)
            self._compaction_failed = True
            llm_context_compaction_failed.send(
                sender=self.write_summary,
                provider_name=self.provider_name,
                model=model,
                prompt_id=self.prompt_id_or_none(),
                error=str(e),
            )
            return None
        return summary

    def summarize_chunks(
        self,
        chunks: list[str],
        previous_summary: Optional[str],
        summary_tokens: int,
        model: str,
        settings: CompactionSettings,
    ) -> Summary:
        """
        Summarize a transcript's chunks, one after the other, each with the summary so far.

        A chunk that the model rejects as too long is summarized in two halves, cut at an entry.

        :param chunks: The chunks, oldest first.
        :param previous_summary: The summary before them, or None.
        :param summary_tokens: The most tokens of the summary.
        :param model: The model that writes it.
        :param settings: The compaction's settings.
        :returns: The summary of everything.
        :raises SummaryError: If a request fails, or a chunk that the model rejects can't be cut.
        """
        pending = deque(chunks)
        summary = previous_summary
        usage: Optional[CompletionUsage] = None
        while pending:
            chunk = pending.popleft()
            try:
                text, chunk_usage = self.summarize_chunk(chunk, summary, summary_tokens, model, settings)
            except SummaryError as e:
                if str(e) != OVERFLOW_FAILURE:
                    raise
                parts = halves(chunk)
                if len(parts) < 2:
                    raise
                # extendleft() adds the halves to the front, in reverse: so the first half comes out first.
                pending.extendleft(reversed(parts))
                continue
            summary = text
            usage = added_usage(usage, chunk_usage)
        written = Summary(text=summary or "", model=model, usage=added_usage(usage, None))
        return written

    def summarize_chunk(
        self,
        chunk: str,
        previous_summary: Optional[str],
        summary_tokens: int,
        model: str,
        settings: CompactionSettings,
    ) -> tuple[str, Optional[CompletionUsage]]:
        """
        Send one request that summarizes a chunk of the transcript, with the summary so far.

        It goes through the prompt's Provider's api, with no tools, at the model's default temperature and reasoning
        effort. Its answer may hold :data:`SUMMARY_REASONING_SHARE` more tokens than the summary, for a model that
        reasons first.

        :param chunk: The chunk.
        :param previous_summary: The summary so far, or None.
        :param summary_tokens: The most tokens of the summary.
        :param model: The model that writes it.
        :param settings: The compaction's settings, whose ``instructions`` the request adds.
        :returns: The summary, and the request's tokens.
        :raises SummaryError: If the provider rejects the request, with ``overflow`` for a request that was too
            long, or the model answers nothing.
        """
        messages = summary_request_messages(chunk, previous_summary, summary_tokens, settings.instructions)
        max_tokens = int(summary_tokens * (1 + SUMMARY_REASONING_SHARE))
        completions_kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: model,
            _InternalKeys.MESSAGES_KEY: messages,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: max_tokens,
        }
        apply_model_quirks(completions_kwargs, model)
        provider_api = self.provider_api
        try:
            response = provider_api.complete(completions_kwargs)
        except Exception as e:  # pylint: disable=broad-exception-caught
            # the provider's api describes its own errors. Anything else fails the summary too, never the prompt.
            rejection = provider_api.rejection_of(e)
            if rejection is None:
                logger.error("the summary of prompt %s failed: %s", self.prompt_id_or_none(), e.__class__.__name__)
                raise SummaryError(f"{e.__class__.__name__}: {e}") from e
            if rejection.exceeds_context_window:
                self.learn_from_overflow(rejection, model)
                raise SummaryError(OVERFLOW_FAILURE) from e
            raise SummaryError(f"{e.__class__.__name__}: {rejection.message}") from e
        text = ""
        if response.choices:
            text = content_text(response.choices[0].message.content).strip()
        if not text:
            raise SummaryError("the model wrote no summary")
        if response.choices[0].finish_reason == "length":
            logger.warning("the summary of prompt %s reached its %s tokens", self.prompt_id_or_none(), max_tokens)
        return text, response.usage

    def prompt_id_or_none(self) -> Optional[int]:
        """
        Return the id of the prompt's chat session, for a log entry.

        :returns: The id, or None without a prompt.
        """
        if self.prompt is None:
            return None
        return self.prompt.pk

    def charge_summary(self, summary: Summary, summarized_now: int) -> None:
        """
        Charge the tokens of a summary to the LLMClient, its Provider and the person billed, and journal the call.

        The journal entry holds the provider, the model and the counts, never the conversation's text: the summary
        itself is in the conversation's history, as the compaction's note.

        :param summary: The summary.
        :param summarized_now: How many messages it summarized.
        """
        if self.prompt is None or self.provider is None:
            return
        llmclient = self.prompt.llmclient
        billed = self.billed_user_profile
        usage = summary.usage
        journal_model_call(
            sender=self.charge_summary,
            thing=SmarterJournalThings.LLM_CLIENT,
            resource_locator=llmclient.record_locator,
            user_id=billed.user.pk if billed is not None else None,
            request={
                "provider": self.provider_name,
                "model": summary.model,
                "purpose": ChargeTypes.COMPACTION.value,
                "summarizedMessages": summarized_now,
            },
            response={"usage": token_usage_document(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)},
            api_key_locator=self.smarter_api_key.record_locator if self.smarter_api_key is not None else "",
        )
        resource_locators = [self.provider.record_locator, llmclient.record_locator]
        try:
            self._create_charge_by_type(
                resource_locators, ChargeTypes.COMPACTION.value, usage=usage, model=summary.model
            )
        except SmarterValueError as e:
            logger.error("the summary of prompt %s was not charged: %s", self.prompt.pk, e)

    # ------------------------------------------------------------------------------------------------------------------
    # overflow
    # ------------------------------------------------------------------------------------------------------------------

    def learn_from_overflow(self, rejection: ProviderRejection, model: str) -> None:
        """
        Remember the context window that a model's rejection named, for this prompt, this process and the model's row.

        :param rejection: The rejection, whose ``context_window`` is the window, or None when it names none.
        :param model: The model that rejected the request.
        """
        if rejection.context_window is None:
            return
        provider_id = self.provider.pk if self.provider is not None else None
        learn_context_window(provider_id, self.provider_name, model, rejection.context_window)

    def compactable(self, completions_kwargs: SmarterDictType) -> SmarterDictType:
        """
        Mark a request as the one whose messages are the conversation's, which a compaction may replace.

        Only the prompt's own requests are: an Interview's or a side-by-side variant's has messages of its own.

        :param completions_kwargs: The request.
        :returns: The same request.
        """
        self._compactable_request = completions_kwargs
        return completions_kwargs

    def recover_from_context_overflow(self, rejection: ProviderRejection, completions_kwargs: SmarterDictType) -> bool:
        """
        Compact the conversation after the model rejected a request as too long, and put it in the request.

        :param rejection: The provider's rejection.
        :param completions_kwargs: The rejected request, whose messages are replaced.
        :returns: True if the request may be sent again.
        """
        if not rejection.exceeds_context_window:
            return False
        if completions_kwargs is not self._compactable_request:
            return False
        if self._overflow_recoveries >= MAX_OVERFLOW_RECOVERIES:
            return False
        self._overflow_recoveries += 1
        model = str(self.model)
        self.learn_from_overflow(rejection, model)
        if rejection.context_window is None:
            # the rejection names no window: the request's own size, less a margin, is more than the model takes.
            messages = as_thread_messages(completions_kwargs.get(_InternalKeys.MESSAGES_KEY) or [])
            size = request_size(messages, completions_kwargs.get(_InternalKeys.TOOLS_KEY))
            rejected_tokens = estimated_tokens(size, characters_per_token(self.messages or []))
            self._overflow_limit = int(rejected_tokens * OVERFLOW_SHARE)
        logger.warning("model %s rejected a request of prompt %s as too long", model, self.prompt_id_or_none())
        compacted = self.compact_context_if_needed(trigger="overflow")
        if not compacted:
            return False
        completions_kwargs[_InternalKeys.MESSAGES_KEY] = self.openai_messages
        return True

    # ------------------------------------------------------------------------------------------------------------------
    # measurement
    # ------------------------------------------------------------------------------------------------------------------

    def measure_request(self, completions_kwargs: SmarterDictType, response: ChatCompletion) -> None:
        """
        Remember the size of a request that the prompt's Provider answered, which its answer's message keeps.

        :param completions_kwargs: The request.
        :param response: The provider's answer.
        """
        messages = as_thread_messages(completions_kwargs.get(_InternalKeys.MESSAGES_KEY) or [])
        size = request_size(messages, completions_kwargs.get(_InternalKeys.TOOLS_KEY))
        self._measured_request = (response.id, size)

    def with_measured_context(self, message: SmarterThreadMessage, response: ChatCompletion) -> SmarterThreadMessage:
        """
        Return the LLM's message with the size of the request that wrote it, from which later requests learn the ratio.

        :param message: The message.
        :param response: The answer that holds it.
        :returns: A copy of the message with ``smarter_context``, or the message itself for an answer that Smarter
            wrote, or whose request wasn't measured.
        """
        measured = self._measured_request
        if measured is None or response.usage is None:
            return message
        response_id, size = measured
        if response_id != response.id or response.usage.prompt_tokens <= 0:
            return message
        context = ContextSize(characters=size.characters, prompt_tokens=response.usage.prompt_tokens)
        measured_message = with_context_size(message, context)
        return measured_message


__all__ = [
    "MAX_OVERFLOW_RECOVERIES",
    "SummaryError",
    "CompactionMixin",
    "Summary",
    "compaction_note_text",
]
