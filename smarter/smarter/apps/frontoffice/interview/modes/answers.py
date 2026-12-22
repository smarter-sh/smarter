"""
The answers of a run, as its record gives them.

A person can go back and change an order or a booking, so a step may have been answered more than once.
:func:`latest_answers` keeps the last answer to each step, and :func:`record_answers` turns those into the record's
:class:`~smarter.apps.frontoffice.interview.modes.models.InterviewRecordAnswer`: the question as the person saw it, the titles of
the options that they picked, and what they wrote. :func:`record_value` adds a field's typed value, which the run keeps
in :attr:`InterviewSession.values <smarter.apps.frontoffice.interview.models.InterviewSession.values>`.

This module is the lowest of the package: the modules of the orders, the attestations and the checklists read the
run's answers through it.
"""

from typing import Optional, Union

from smarter.apps.backoffice.prompt.models import ContentChoice, ContentChoiceAnswer
from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.models import InterviewRecordAnswer


def latest_answers(run: InterviewSession) -> dict[str, ContentChoiceAnswer]:
    """
    Return the last answer to each step of a run: an order that a person changed has its new answers.

    :param run: The run.
    :returns: The answers, by step.
    """
    answers: dict[str, ContentChoiceAnswer] = {}
    rows = ContentChoice.objects.filter(interview_session=run, answer__isnull=False).select_related("answer")
    for row in rows.order_by("id"):
        if row.step == CONFIRM_STEP:
            continue
        # the related name of ContentChoiceAnswer.content_choice, which select_related() fetched.
        answer: ContentChoiceAnswer = getattr(row, "answer")
        answers[row.step] = answer
    return answers


def record_answers(run: InterviewSession) -> list[InterviewRecordAnswer]:
    """
    Return the last answer to each step of a run, in the order that the person answered them.

    :param run: The run.
    :returns: The answers.
    """
    latest = latest_answers(run)
    answers = []
    for name, answer in latest.items():
        row = answer.content_choice
        picks = []
        for number in answer.picks:
            option = row.options[number - 1]
            picks.append(option.get("title") or f"option {number}")
        value = record_value(run, name)
        record_answer = InterviewRecordAnswer(
            step=name,
            question=row.question,
            picks=picks,
            other=answer.other,
            value=value,
        )
        answers.append(record_answer)
    return answers


def record_value(run: InterviewSession, step: str) -> Optional[Union[InterviewAddress, str]]:
    """
    Return the typed value of a run's answer to a field, as its record gives it.

    :param run: The run.
    :param step: The step's name.
    :returns: An address, a date and time as ISO 8601, or None for an answer without a typed value.
    """
    values = run.values or {}
    value = values.get(step)
    if isinstance(value, dict):
        address = InterviewAddress(**value)
        return address
    if isinstance(value, str) and value:
        return value
    return None


__all__ = ["latest_answers", "record_answers", "record_value"]
