"""
What a field's ``validator.tool`` said about an answer, and the suggestions that the person chooses from.

A field may name a validator: any of the LLMClient's tools, e.g. an Extension that checks an address against a geocoder
(ADR-039). Once the answer passes the format's own checks, and an address is sorted into its parts, the harness calls
the tool with :func:`validation_arguments`: the step's name, its question, the person's words and the typed value.
:func:`validation_of` reads the tool's result, a JSON object whose ``status`` is one of:

- ``valid``: the answer stands. A ``value`` in the result replaces the answer's typed value, e.g. the address as the
  geocoder found it, with its postal code. The person's own words are kept beside it, as always.
- ``invalid``: the answer is refused, for the result's ``reason``, which the person reads before the step is asked
  again.
- ``suggestions``: the answer is close, and the result's ``suggestions`` are the values that it could be, e.g. two
  streets of the same name. Smarter lists them, numbered (:func:`suggestions_text`), and keeps them on the run
  (:func:`save_suggestions`). A reply of just a number picks one (:func:`picked_suggestion`), which is saved without
  calling the tool again, since the tool offered it. Any other reply is a new answer.

Any other result is a failure: the tool isn't one of the LLMClient's, a Guardrail blocked the call, the tool failed, or
its result has no status that Smarter knows. Smarter can't take the answer unchecked, so it tells the person that it
couldn't check it, and asks the step again (:data:`VALIDATION_FAILED_TEXT`).

An address field's ``value`` and ``suggestions`` must be addresses with a first line, a city and a country, which
:class:`~smarter.apps.frontoffice.interview.formats.addresses.InterviewAddress` checks, and which the record gives the
submit tool as the answer's ``value``. Any other field's are text.
"""

import json
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, JsonValue, ValidationError

from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress
from smarter.apps.frontoffice.interview.manifest.enum import SAMInterviewFieldFormat
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.lib.typing import SmarterDictType

VALID = "valid"
"""The status of a result that accepts the answer."""

INVALID = "invalid"
"""The status of a result that refuses the answer, for its reason."""

SUGGESTIONS = "suggestions"
"""The status of a result that offers the values that the answer could be."""

FAILED = "failed"
"""The status that Smarter gives a call that failed, or whose result it can't read.

A tool never answers it.
"""

MAX_SUGGESTIONS = 9
"""The most suggestions that Smarter shows: each is picked with one digit."""

SUGGESTIONS_KEY = "smarter.suggestions"
"""
The key under which a run keeps the suggestions that wait for a pick, by step name.

It is a key of :attr:`InterviewSession.values <smarter.apps.frontoffice.interview.models.InterviewSession.values>`,
whose other keys are step names. A step's name is snake_case, so no step can be named this.
"""

INVALID_TEXT = "That answer wasn't accepted: {reason}"
"""What the person reads when the validator refuses their answer."""

INVALID_WITHOUT_REASON_TEXT = "That answer wasn't accepted. Please check it, and send it again."
"""What the person reads when the validator refuses their answer without saying why."""

SUGGESTIONS_TEXT = "Did you mean one of these? Reply with its number, or send another answer."
"""What opens the list of suggestions."""

VALIDATION_FAILED_TEXT = "Smarter couldn't check that answer just now. Please send it again."
"""What the person reads when the validator failed."""


class InterviewValidation(BaseModel):
    """What a validator said about an answer."""

    status: Literal["valid", "invalid", "suggestions", "failed"] = Field(
        ..., description="valid, invalid or suggestions, as the tool said, or failed."
    )
    reason: str = Field(
        default="",
        description="Why the tool refused the answer, which the person reads, or what failed, for the prompt engineer.",
    )
    value: Optional[Union[InterviewAddress, str]] = Field(
        default=None, description="The value that replaces the answer's own, if the tool gave one."
    )
    suggestions: list[Union[InterviewAddress, str]] = Field(
        default_factory=list, description="The values that the person chooses from."
    )


def validation_arguments(step: SAMInterviewSpecStep, words: str, value: Optional[JsonValue]) -> SmarterDictType:
    """
    Return the arguments of the call of a field's validator.

    :param step: The field.
    :param words: The person's answer, as Smarter saves it.
    :param value: Its typed value: an address's parts, a date and time as ISO 8601, or None for a format without one.
    :returns: ``step``, ``question``, ``answer`` and ``value``, which a tool reads as JSON.
    """
    arguments: SmarterDictType = {
        "step": step.name,
        "question": step.prompt,
        "answer": words,
        "value": value,
    }
    return arguments


def typed_value(step: SAMInterviewSpecStep, raw: JsonValue) -> Union[InterviewAddress, str]:
    """
    Return a value from a validator's result, as the field's format types it.

    :param step: The field.
    :param raw: The value, as the result gave it.
    :returns: An address, for an address field, or the text of any other.
    :raises ValueError: If an address field's value isn't an address with a first line, a city and a country, or
        another field's isn't text.
    """
    if step.field_format == SAMInterviewFieldFormat.ADDRESS.value:
        if not isinstance(raw, dict):
            raise ValueError("an address field's value must be an address")
        address = InterviewAddress.model_validate(raw)
        has_required_parts = bool(address.line1 and address.city and address.country)
        if not has_required_parts:
            raise ValueError("an address needs a first line, a city and a country")
        return address
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("a field's value must be text")
    return raw.strip()


def failed(reason: str) -> InterviewValidation:
    """
    Return the validation of a call that failed.

    :param reason: What failed, for the prompt engineer.
    :returns: The validation.
    """
    validation = InterviewValidation(status="failed", reason=reason)
    return validation


def valid_result(step: SAMInterviewSpecStep, parsed: SmarterDictType) -> InterviewValidation:
    """
    Return the validation of a result whose status is valid.

    :param step: The field.
    :param parsed: The result, as a JSON object.
    :returns: The validation, with the result's value if it gave one, or ``failed`` if that value doesn't fit the
        field.
    """
    raw_value = parsed.get("value")
    if raw_value is None:
        return InterviewValidation(status="valid")
    try:
        value = typed_value(step, raw_value)
    except (ValueError, ValidationError) as e:
        return failed(f"its value doesn't fit the field: {e}")
    return InterviewValidation(status="valid", value=value)


def invalid_result(parsed: SmarterDictType) -> InterviewValidation:
    """
    Return the validation of a result whose status is invalid.

    :param parsed: The result, as a JSON object.
    :returns: The validation, with the result's reason, or none if it gave no text.
    """
    reason = parsed.get("reason")
    if not isinstance(reason, str):
        reason = ""
    return InterviewValidation(status="invalid", reason=reason.strip())


def suggestions_result(step: SAMInterviewSpecStep, parsed: SmarterDictType) -> InterviewValidation:
    """
    Return the validation of a result whose status is suggestions.

    :param step: The field.
    :param parsed: The result, as a JSON object.
    :returns: The validation, with the first :data:`MAX_SUGGESTIONS` suggestions, or ``failed`` if there are none, or
        one of them doesn't fit the field.
    """
    raw_suggestions = parsed.get("suggestions")
    if not isinstance(raw_suggestions, list) or not raw_suggestions:
        return failed("its suggestions aren't a list of values")
    suggestions = []
    try:
        for raw_suggestion in raw_suggestions[:MAX_SUGGESTIONS]:
            suggestions.append(typed_value(step, raw_suggestion))
    except (ValueError, ValidationError) as e:
        return failed(f"a suggestion doesn't fit the field: {e}")
    return InterviewValidation(status="suggestions", suggestions=suggestions)


def validation_of(step: SAMInterviewSpecStep, result: str) -> InterviewValidation:
    """
    Return what a validator's result says about an answer.

    :param step: The field.
    :param result: The tool's result, as the LLM would read it.
    :returns: The validation: ``failed`` if the result isn't a JSON object with a status that Smarter knows, or its
        value or suggestions don't fit the field's format.
    """
    try:
        parsed = json.loads(result)
    except ValueError:
        return failed("its result isn't JSON")
    if not isinstance(parsed, dict):
        return failed("its result isn't a JSON object")
    status = parsed.get("status")
    if status == VALID:
        return valid_result(step, parsed)
    if status == INVALID:
        return invalid_result(parsed)
    if status == SUGGESTIONS:
        return suggestions_result(step, parsed)
    return failed(f"its status isn't {VALID}, {INVALID} or {SUGGESTIONS}")


def value_text(value: Union[InterviewAddress, str]) -> str:
    """
    Return a value as the person reads it.

    :param value: An address, or text.
    :returns: The address on one line, or the text.
    """
    if isinstance(value, InterviewAddress):
        return value.one_line()
    return value


def invalid_text(validation: InterviewValidation) -> str:
    """
    Return what the person reads when the validator refused their answer.

    :param validation: The validation, whose status is invalid.
    :returns: The tool's reason, or a request to check the answer when it gave none.
    """
    if not validation.reason:
        return INVALID_WITHOUT_REASON_TEXT
    text = INVALID_TEXT.format(reason=validation.reason)
    return text


def suggestions_text(suggestions: list[Union[InterviewAddress, str]]) -> str:
    """
    Return the list of suggestions that the person picks from, numbered from 1.

    :param suggestions: The suggestions.
    :returns: :data:`SUGGESTIONS_TEXT`, then one line for each suggestion, e.g. ``1. 100 Main St, Toronto, ON, CA``.
    """
    lines = [SUGGESTIONS_TEXT, ""]
    number = 1
    for suggestion in suggestions:
        lines.append(f"{number}. {value_text(suggestion)}")
        number += 1
    text = "\n".join(lines)
    return text


def json_of(value: Union[InterviewAddress, str]) -> JsonValue:
    """
    Return a value as the run keeps it.

    :param value: An address, or text.
    :returns: The address's parts, or the text.
    """
    if isinstance(value, InterviewAddress):
        return value.model_dump(mode="json")
    return value


def save_suggestions(run: InterviewSession, step: str, suggestions: list[Union[InterviewAddress, str]]) -> None:
    """
    Keep the suggestions that wait for the person's pick, or forget them.

    The prompt's harness queues the run's save when the prompt ends.

    :param run: The run.
    :param step: The field's name.
    :param suggestions: The suggestions, or an empty list to forget the field's.
    """
    values = dict(run.values or {})
    waiting = dict(values.get(SUGGESTIONS_KEY) or {})
    if not suggestions and step not in waiting:
        return
    if suggestions:
        kept = []
        for suggestion in suggestions:
            kept.append(json_of(suggestion))
        waiting[step] = kept
    else:
        waiting.pop(step)
    if waiting:
        values[SUGGESTIONS_KEY] = waiting
    else:
        values.pop(SUGGESTIONS_KEY, None)
    run.values = values


def picked_suggestion(run: InterviewSession, step: SAMInterviewSpecStep, words: str) -> Optional[JsonValue]:
    """
    Return the suggestion that the person picked by its number, if their reply is just a number.

    :param run: The run.
    :param step: The field whose suggestions wait.
    :param words: The person's reply.
    :returns: The suggestion, as the run keeps it, or None if no suggestions wait, or the reply isn't the number of
        one of them.
    """
    values = run.values or {}
    waiting = values.get(SUGGESTIONS_KEY) or {}
    if not isinstance(waiting, dict):
        return None
    suggestions = waiting.get(step.name)
    if not isinstance(suggestions, list):
        return None
    reply = words.strip().rstrip(".")
    if not reply.isdigit():
        return None
    number = int(reply)
    if not 1 <= number <= len(suggestions):
        return None
    suggestion = suggestions[number - 1]
    return suggestion


__all__ = [
    "FAILED",
    "INVALID",
    "MAX_SUGGESTIONS",
    "SUGGESTIONS",
    "SUGGESTIONS_KEY",
    "VALID",
    "VALIDATION_FAILED_TEXT",
    "InterviewValidation",
    "failed",
    "invalid_result",
    "invalid_text",
    "json_of",
    "picked_suggestion",
    "save_suggestions",
    "suggestions_result",
    "suggestions_text",
    "typed_value",
    "validation_arguments",
    "valid_result",
    "validation_of",
    "value_text",
]
