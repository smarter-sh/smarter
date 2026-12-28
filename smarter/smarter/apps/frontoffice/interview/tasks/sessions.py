"""
Celery tasks that save the Interview runs of chat sessions.

A run is an :class:`~smarter.apps.frontoffice.interview.models.InterviewSession`: one person's way through an
Interview, in one chat session. Each prompt of the session that changes the run queues its state once, when the prompt
ends, with :func:`~smarter.apps.frontoffice.interview.tasks.queue.queue_save_interview_session`, never with
``.delay()`` (ADR-030, rule 10), so the person's reply never waits for the database.

A chat session holds one run, so the task finds the run by its chat session, and saves a run that the prompt started,
whose id the prompt never knew.
"""

from django.db import DataError

from smarter.apps.frontoffice.interview.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)

NOT_RETRYABLE = (DataError,)
"""The errors that fail the same way on every retry, e.g. a value that is too long for its column."""


@app.task(
    name=f"{TASK_NAME_PREFIX}.save_interview_session",
    autoretry_for=(Exception,),
    dont_autoretry_for=NOT_RETRYABLE,
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def save_interview_session(prompt_id: int, interview_id: int, state: SmarterDictType) -> None:
    """
    Insert or update the Interview run of a chat session.

    An error is retried, except those of :data:`NOT_RETRYABLE`.

    :param prompt_id: The id of the Prompt, the chat session.
    :param interview_id: The id of the Interview.
    :param state: The run's fields, from :meth:`~smarter.apps.frontoffice.interview.models.InterviewSession.state`.
    """
    defaults = dict(state)
    defaults["interview_id"] = interview_id
    run, created = InterviewSession.objects.update_or_create(prompt_id=prompt_id, defaults=defaults)
    logger.debug("prompt %s: saved Interview run %s, created=%s.", prompt_id, run.pk, created)


__all__ = ["save_interview_session"]
