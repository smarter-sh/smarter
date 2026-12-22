"""
A checklist's checks: each one passes, fails or doesn't apply, and a failure says why.

A ``check`` step has three options, in the order of
:data:`~smarter.apps.frontoffice.interview.modes.const.CHECK_RESULTS`. :func:`check_result` names the one that the person picked,
and :func:`check_error` refuses a failure without a note, because an inspection that records only "fail" can't be
acted on. In a chat that doesn't show the buttons, :func:`check_answer_from_words` reads an answer such as
"fail: the latch is broken".

At the end of the run, :func:`failures_of` lists the failed checks, with their notes, for the run's record, so that
the submit tool can open a work order for each one without reading every answer.
"""

from typing import Optional

from smarter.apps.frontoffice.interview.engine import steps_of
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCheckResult,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.models import Interview, InterviewSession
from smarter.apps.frontoffice.interview.modes.answers import latest_answers
from smarter.apps.frontoffice.interview.modes.const import CHECK_RESULTS, CHECK_WORDS
from smarter.apps.frontoffice.interview.modes.models import InterviewRecordFailure


def check_result(picks: list[int]) -> str:
    """
    Return a check's result.

    :param picks: The answer's picks: one of 1, 2 and 3.
    :returns: ``pass``, ``fail`` or ``na``.
    """
    return CHECK_RESULTS[picks[0] - 1]


def check_error(picks: list[int], other: str) -> str:
    """
    Return what is wrong with the answer to a check.

    :param picks: The answer's picks.
    :param other: The person's note.
    :returns: What to fix, or empty if the answer picks one result, and a failure has a note.
    """
    if len(picks) != 1:
        return "Please pick one: pass, fail or doesn't apply."
    if check_result(picks) == SAMInterviewCheckResult.FAIL.value and not other.strip():
        return "Please say what is wrong."
    return ""


def check_answer_from_words(words: str) -> Optional[tuple[list[int], str]]:
    """
    Read the answer to a check from a person's words, e.g. "fail: the latch is broken".

    :param words: Their message, without the whitespace around it.
    :returns: The picks and the note, or None if the words don't start with a result or its number.
    """
    folded = words.casefold()
    for word, result in CHECK_WORDS.items():
        if folded.startswith(word):
            note = words[len(word) :].strip(" :-,.")
            number = CHECK_RESULTS.index(result) + 1
            return [number], note
    first = folded[:1]
    if first in ("1", "2", "3"):
        note = words[1:].strip(" :-,.")
        return [int(first)], note
    return None


def failures_of(run: InterviewSession) -> list[InterviewRecordFailure]:
    """
    Return the checks of a checklist's run that failed.

    :param run: The run.
    :returns: The failures, with their notes.
    """
    types = step_types(run.interview)
    failures = []
    for name, answer in latest_answers(run).items():
        if types.get(name) != SAMInterviewStepType.CHECK.value:
            continue
        if check_result(answer.picks) != SAMInterviewCheckResult.FAIL.value:
            continue
        failure = InterviewRecordFailure(step=name, check=answer.content_choice.question, note=answer.other)
        failures.append(failure)
    return failures


def step_types(interview: Interview) -> dict[str, str]:
    """
    Return the type of each of an Interview's steps.

    :param interview: The Interview.
    :returns: The types, by step name.
    """
    types = {}
    for step in steps_of(interview):
        types[step.name] = step.type
    return types


__all__ = ["check_result", "check_error", "check_answer_from_words", "failures_of", "step_types"]
