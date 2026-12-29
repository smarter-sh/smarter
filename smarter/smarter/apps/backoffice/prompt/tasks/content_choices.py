"""
Celery tasks that save the questions asked in chat sessions, and the people's answers.

A question is a :class:`~smarter.apps.backoffice.prompt.models.ContentChoice`: one that the LLM asked with a tool,
a side-by-side pair of an A/B test, or a step of an Interview. Its answer is a
:class:`~smarter.apps.backoffice.prompt.models.ContentChoiceAnswer`. The prompt that asks or answers a question queues
its row with a function of :mod:`smarter.apps.backoffice.prompt.tasks.queue`, never with ``.delay()`` (ADR-030,
rule 10), so the person's reply never waits for the database.

A question is found by its natural key, the chat session and the id of the message that shows it, so the tasks save
rows whose ids the prompt never knew. An answer whose question isn't saved yet raises, and Celery tries it again.
"""

from typing import Optional

from django.db import DataError

from smarter.apps.backoffice.prompt.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.prompt.models import ContentChoice, ContentChoiceAnswer
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app


def should_log(level):
    """
    Return whether the tasks' DEBUG and INFO messages are logged.

    :param level: The message's level, which is ignored.
    :returns: True if the ``TASK_LOGGING`` or ``PROMPT_LOGGING`` waffle switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.TASK_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PROMPT_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)

NOT_RETRYABLE = (DataError,)
"""The errors that fail the same way on every retry, e.g. a value too long for its column."""

CONTENT_CHOICE_FIELDS = (
    "tool_call_id",
    "kind",
    "question",
    "options",
    "min_picks",
    "max_picks",
    "allow_other",
    "step",
    "experiment",
)
"""The fields of a question that the prompt that asks it sets, which :func:`save_content_choice` saves."""


def content_choice_fields(row: ContentChoice) -> SmarterDictType:
    """
    Return the fields of a question that :func:`save_content_choice` saves, as values that Celery can send.

    :param row: The question, which needn't be saved.
    :returns: Each of :data:`CONTENT_CHOICE_FIELDS`, by its name.
    """
    fields: SmarterDictType = {}
    for name in CONTENT_CHOICE_FIELDS:
        fields[name] = getattr(row, name)
    return fields


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_content_choice",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_content_choice(prompt_id: int, message_id: str, fields: SmarterDictType, interview: bool = False) -> None:
    """
    Celery task: insert, or update, the row of a question that a chat session asked.

    :param prompt_id: The id of the Prompt, the chat session.
    :param message_id: The id of the message that shows the question.
    :param fields: Its fields, from :func:`content_choice_fields`.
    :param interview: Whether the chat session's Interview run asked it. A chat session holds one run, which is found by
        the session.
    :raises InterviewSession.DoesNotExist: If the run isn't saved yet. Celery tries again.
    """
    defaults = dict(fields)
    if interview:
        # imported here: the interview app's models import this app's, which this module imports.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.interview.models import InterviewSession

        run = InterviewSession.objects.get(prompt_id=prompt_id)
        defaults["interview_session"] = run
    row, created = ContentChoice.objects.update_or_create(prompt_id=prompt_id, message_id=message_id, defaults=defaults)
    logger.debug("prompt %s: saved question %s, created=%s.", prompt_id, row.pk, created)


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_content_choice_answer",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_content_choice_answer(  # pylint: disable=too-many-arguments
    prompt_id: int,
    message_id: str,
    picks: list[int],
    other: str = "",
    no_opinion: bool = False,
    correct: Optional[bool] = None,
    points: Optional[float] = None,
) -> None:
    """
    Celery task: save the person's answer to a question, and a quiz's grade of it.

    The answer replaces any earlier one: a person who changes an order answers its steps again.

    :param prompt_id: The id of the Prompt, the chat session.
    :param message_id: The id of the message that shows the question.
    :param picks: The numbers of the options that the person picked, from 1.
    :param other: The answer that the person wrote themselves, as the LLM read it, or empty.
    :param no_opinion: Whether the person answered a pair that they have no opinion either way.
    :param correct: Whether a quiz's answer earned all of its points, or None for anything else.
    :param points: The points that it earned, or None for anything else.
    :raises ContentChoice.DoesNotExist: If the question isn't saved yet. Celery tries again.
    """
    row = ContentChoice.objects.get(prompt_id=prompt_id, message_id=message_id)
    defaults = {"picks": picks, "other": other, "no_opinion": no_opinion}
    ContentChoiceAnswer.objects.update_or_create(content_choice=row, defaults=defaults)
    if correct is not None or points is not None:
        row.correct = correct
        row.points = points
        row.save(update_fields=["correct", "points", "updated_at"])
    logger.debug("prompt %s: saved the answer to question %s.", prompt_id, row.pk)


__all__ = ["CONTENT_CHOICE_FIELDS", "content_choice_fields", "save_content_choice", "save_content_choice_answer"]
