"""
The one place that queues the interview app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). So this module is where to look for what
queues a task, and the one place that a test patches so that nothing reaches a real worker.
"""

from django.db import transaction

from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .sessions import save_interview_session

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROMPT_LOGGING]
)


def queue_save_interview_session(run: InterviewSession) -> None:
    """
    Queue the task that saves the Interview run of a chat session.

    The harness calls it once, when a prompt that changed the run ends: see
    :meth:`~smarter.apps.frontoffice.interview.runner.runner.InterviewRunner.save_run`. The task,
    :func:`~smarter.apps.frontoffice.interview.tasks.sessions.save_interview_session`, is queued once the current
    transaction commits.

    :param run: The run, saved or not, as the prompt left it.
    """
    prompt_id = run.prompt_id  # type: ignore[attr-defined]
    interview_id = run.interview_id  # type: ignore[attr-defined]
    state = run.state()
    transaction.on_commit(lambda: save_interview_session.delay(prompt_id, interview_id, state))


__all__ = ["queue_save_interview_session"]
