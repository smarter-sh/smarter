"""
The Celery task that reports an Orchestrator run to the user in the conversation that started it.

When a run ends or asks a question, Smarter sends a message to the conversation's LLMClient, which then informs the user
in its own words. The message is identified as the platform's by its source,
:data:`~smarter.apps.backoffice.orchestrator.const.REPORT_SOURCE` (:mod:`smarter.apps.backoffice.prompt.turns`).
"""

from smarter.apps.backoffice.orchestrator.const import REPORT_SOURCE, TASK_NAME_PREFIX
from smarter.apps.backoffice.orchestrator.models import OrchestrationRun
from smarter.apps.backoffice.orchestrator.models.orchestration_run import (
    OrchestrationRunStatus,
)
from smarter.apps.backoffice.prompt.turns import is_answering
from smarter.apps.core.journal.context import journal_context
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

MAXIMUM_ATTEMPTS = 120
"""The maximum number of times that the task checks whether the conversation is idle.

The checks are 10 seconds apart, so a report is delayed by at most 20 minutes. It is then sent even if another prompt is
still running.
"""

NOT_THE_PERSON = "This message is from Smarter, not from the person, who hasn't written anything new. "
"""The opening of every report message, which tells the LLMClient that the user did not write it."""

ASK = (
    "Your team waits for an answer to this question: {question}\n\nIf the conversation, or anything else that you know of "
    "the work, answers it already, answer the team yourself, and tell the person in a sentence. If not, ask the person, in "
    "their own terms, with your recommendation."
)
"""The instructions to the LLMClient when the run is waiting for an answer to a question."""

REPORT = (
    "Your team's run has ended. Its status is {status}.\n\n{outcome}\n\nLook at what the team made where that matters. "
    "Then tell the person in a few plain sentences what they have now, what failed and why, and what you recommend as the "
    "next step."
)
"""The instructions to the LLMClient when the run has ended."""


def report_message(run: OrchestrationRun) -> str:
    """
    Compose the message that instructs an LLMClient to report on a run.

    :param run: The run, which is either waiting or has ended.
    :returns: The message, which contains the run's question, or its status, result and error.
    """
    if run.status == OrchestrationRunStatus.WAITING:
        return NOT_THE_PERSON + ASK.format(question=run.question)
    outcome = "It gave no result."
    result = run.result.get("text") if isinstance(run.result, dict) else None
    if result:
        outcome = f"Its result: {result}"
    if run.error_message:
        outcome = f"{outcome}\n\nWhy it ended: {run.error_message}"
    return NOT_THE_PERSON + REPORT.format(status=run.status, outcome=outcome)


@app.task(
    name=f"{TASK_NAME_PREFIX}.report_orchestration_run",
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def report_orchestration_run(run_id: int, status: str, attempt: int = 1) -> bool:
    """
    Prompt the LLMClient of the conversation that started a run to report on it.

    If another prompt of the conversation is running, the task requeues itself, up to :data:`MAXIMUM_ATTEMPTS`. Nothing
    is reported if the report is out of date, because the run's status has changed or the conversation has started a
    later run of the same Orchestrator.

    The report is charged to the user who started the run, like any other prompt of theirs. If it fails, the run's plan
    and result are unaffected.

    :param run_id: The id of the run.
    :param status: The run's status when the report was queued.
    :param attempt: The number of this attempt, starting at 1.
    :returns: True if the report was sent.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.prompting import (
        SmarterLLMClientPromptError,
        send_message,
    )

    from .queue import queue_report_orchestration_run

    runs = OrchestrationRun.objects.select_related("prompt__llmclient", "started_by__user")
    run = runs.filter(pk=run_id).first()
    if run is None or run.prompt is None:
        logger.info("run %s: its conversation was deleted, so nothing is reported", run_id)
        return False
    user_profile = run.started_by
    if user_profile is None:
        logger.info("run %s: the person who started it was deleted, so nothing is reported", run_id)
        return False
    session = run.prompt
    later_runs = OrchestrationRun.objects.filter(
        prompt_id=session.pk, orchestrator_id=run.orchestrator.pk, pk__gt=run.pk
    )
    if run.status != status or later_runs.exists():
        logger.info("run %s has gone on since, so nothing is reported", run_id)
        return False
    if is_answering(session.pk) and attempt < MAXIMUM_ATTEMPTS:
        queue_report_orchestration_run(run_id, status, attempt + 1)
        return False
    try:
        with journal_context(session.llmclient.record_locator):
            send_message(
                session,
                report_message(run),
                acting=user_profile.user,
                prompting_user_profile=user_profile,
                source=REPORT_SOURCE,
            )
    except SmarterLLMClientPromptError as e:
        logger.error("run %s: its conversation's LLMClient failed to report it: %s", run_id, type(e).__name__)
        return False
    return True


__all__ = ["report_message", "report_orchestration_run"]
