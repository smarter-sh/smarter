"""The Celery task that has a conversation's LLMClient tell its person what a run did, or needs to know."""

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
"""How often a report waits for the prompt that runs: for 20 minutes, 10 seconds at a time."""

NOT_THE_PERSON = "This message is from Smarter, not from the person, who hasn't written anything new. "
"""How each message begins that has an LLMClient report."""

ASK = (
    "Your team waits for an answer to this question: {question}\n\nIf the conversation, or anything else that you know of "
    "the work, answers it already, answer the team yourself, and tell the person in a sentence. If not, ask the person, in "
    "their own terms, with your recommendation."
)
"""What the LLMClient is asked to do when the run has a question."""

REPORT = (
    "Your team's run has ended. Its status is {status}.\n\n{outcome}\n\nLook at what the team made where that matters. "
    "Then tell the person in a few plain sentences what they have now, what failed and why, and what you recommend as the "
    "next step."
)
"""What the LLMClient is asked to do when the run has ended."""


def report_message(run: OrchestrationRun) -> str:
    """
    Return the message that has an LLMClient report a run.

    :param run: The run, which waits or has ended.
    :returns: The message, with the run's question, or its result.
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
    Have the LLMClient of the conversation that started a run report it there, once no other prompt of the chat runs.

    The person who started the run pays for the report, as for any prompt of theirs. If it fails, the run still has its
    plan and its result.

    :param run_id: The run's id.
    :param status: The run's status when the report was queued.
    :param attempt: How often the task has looked for its turn.
    :returns: True if the run was reported.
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
