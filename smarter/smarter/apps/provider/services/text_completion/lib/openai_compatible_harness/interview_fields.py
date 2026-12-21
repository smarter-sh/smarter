"""
Read the typed value of an Interview's ``field`` step whose format has one: an address, or a date and time.

A field keeps the person's own words as its answer. Two formats also have a value that a program can use without
reading those words again: an ``address`` field's parts, which the LLM sorts (:mod:`smarter.apps.interview.formats.addresses`),
and a ``datetime`` field's moment, as ISO 8601 with its offset from UTC (:mod:`smarter.apps.interview.formats.datetimes`).
:meth:`InterviewFieldsMixin.field_value_error` reads the value once the answer has passed the format's own checks, and
keeps it in :attr:`InterviewSession.values <smarter.apps.interview.models.InterviewSession.values>`, by step name. The
run's record gives it to the submit tool as the answer's ``value``.

An address the LLM can't complete, e.g. one without a city, isn't saved: Smarter asks the person for the missing part,
and asks the step again, as it does for any answer that doesn't fit. The LLM's tokens are charged with Smarter's reply,
as a quiz's grading is: see :attr:`InterviewGenerationMixin.interview_usage
<smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_generation.InterviewGenerationMixin.interview_usage>`.
"""

from typing import Optional, cast

from pydantic import JsonValue

from smarter.apps.interview.engine.notes import sorted_address_note
from smarter.apps.interview.formats.addresses import (
    InterviewAddress,
    address_error,
    address_from,
    address_messages,
)
from smarter.apps.interview.formats.datetimes import datetime_value
from smarter.apps.interview.manifest.enum import SAMInterviewFieldFormat
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import InterviewSession
from smarter.apps.interview.modes import is_skipped
from smarter.apps.prompt.contract.models import PromptChatApiContentChoiceAnswer
from smarter.apps.prompt.receivers import prompt_id
from smarter.apps.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.completions import (
    CompletionsMixin,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_generation import (
    InterviewGenerationMixin,
)
from smarter.lib import logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


def words_as_saved(other: str, message: str) -> str:
    """
    Return the words of an answer as Smarter saves them, and as the LLM reads them.

    :param other: What the answer says the person wrote.
    :param message: The person's message, as the input Guardrails left it.
    :returns: The answer's words, or the message when the words aren't in it: a Guardrail redacted them, and the
        redacted message is what Smarter keeps.
    """
    if other and other not in message:
        return message
    return other


class InterviewFieldsMixin(InterviewGenerationMixin):
    """
    Read and keep the typed value of a field whose format is address or datetime.

    See the module's docstring.
    """

    def field_value_error(
        self, run: InterviewSession, step: SAMInterviewSpecStep, answer: PromptChatApiContentChoiceAnswer
    ) -> str:
        """
        Read the typed value of the answer to a field, keep it on the run, and return what is wrong with it.

        :param run: The run.
        :param step: A field whose answer passed its format's checks.
        :param answer: The answer.
        :returns: What the person should add to an address that lacks a part (see
            :func:`~smarter.apps.interview.formats.addresses.address_error`), in which case nothing is kept, or empty. A
            skipped field, and one whose format has no typed value, keep none.
        """
        words = words_as_saved(answer.other, self.input_text or "")
        value: Optional[JsonValue] = None
        if is_skipped(step, words):
            value = None
        elif step.field_format == SAMInterviewFieldFormat.ADDRESS.value:
            address = self.sort_address(step, words)
            error = address_error(address)
            if error:
                return error
            value = cast(InterviewAddress, address).model_dump(mode="json")
        elif step.field_format == SAMInterviewFieldFormat.DATETIME.value:
            value = datetime_value(step, words)
        save_field_value(run, step.name, value)
        return ""

    def sort_address(self, step: SAMInterviewSpecStep, words: str) -> Optional[InterviewAddress]:
        """
        Have the LLMClient's model sort an address into its parts.

        Its tokens are charged with Smarter's reply: see :attr:`interview_usage`.

        :param step: A field whose format is address.
        :param words: The person's answer, as Smarter saves it.
        :returns: The address, or None if the LLM's reply isn't one.
        """
        completions_kwargs: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: address_messages(step, words),
        }
        # the harness that this mixin is part of also sends requests with CompletionsMixin, which comes later in its
        # method resolution order: see OpenAICompatibleHarness. cast() says so to the type checker.
        harness = cast(CompletionsMixin, self)
        response = harness.create_completion(completions_kwargs)
        self.add_interview_usage(response.usage)
        reply = ""
        if response.choices:
            reply = response.choices[0].message.content or ""
        address = address_from(reply)
        tokens = 0
        if response.usage is not None:
            tokens = response.usage.total_tokens
        self.append_interview_note(sorted_address_note(step, address is not None, tokens))
        # the address is the person's: the log says only whether the LLM found one.
        logger.info(
            "prompt %s: the LLM sorted the address of step %s: found %s.",
            prompt_id(self.prompt),
            step.name,
            address is not None,
        )
        return address


def save_field_value(run: InterviewSession, step: str, value: Optional[JsonValue]) -> None:
    """
    Keep the typed value of a run's field, or forget the one that an earlier answer to it had.

    :param run: The run.
    :param step: The field's name.
    :param value: The value, or None for an answer without one.
    """
    values = dict(run.values or {})
    if value is None and step not in values:
        return
    if value is None:
        values.pop(step)
    else:
        values[step] = value
    run.values = values
    run.save(update_fields=["values"])


__all__ = ["InterviewFieldsMixin", "save_field_value", "words_as_saved"]
