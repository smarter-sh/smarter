"""
The team: how App Builder has several LLMClients build an entire app in the background.

A large app takes many steps: research, a design, and a manifest for each resource. App Builder can do the work itself,
in the conversation, or delegate it to its team (ADR-052, decision 8). The team is an Orchestrator, a SAM resource that
breaks an objective down into a plan and assigns each step to an LLMClient. While the team works, the user can close the
page, or continue to talk with App Builder.

**How it works**

For example, the user agrees to the design of the clinic's app, and asks App Builder to build all of it:

1. App Builder's LLM uses its ``smarter_app_start_team`` tool, which
   :mod:`~smarter.apps.frontoffice.appbuilder.assistant.teamwork` implements. The tool calls :func:`start_run`, with the
   objective.
2. :func:`start_run` checks that the team can start, and queues an
   :class:`~smarter.apps.backoffice.orchestrator.models.OrchestrationRun`, which a Celery worker executes.
3. The members of the team write the app's files, with App Builder's own tools.
   :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader` gives each member the tools that it may use.
4. With every message from the user, :func:`run_text` describes the state of the run to App Builder's LLM: the plan, the
   status of each step, and any question that the team has for the user.
5. The user can stop the team at any time. :func:`cancel_latest_run` cancels the run, and keeps the files that the team
   has written.

**Rules**

- A project has at most one unfinished run at a time.
- The project's owner is charged for the run.
- When the user deletes the conversation, :func:`end_runs` cancels the unfinished runs, and returns the conversations of
  the team's members, so that the caller can delete those too.
"""

from typing import Optional

from smarter.apps.backoffice.orchestrator.exceptions import SmarterOrchestratorException
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
)
from smarter.apps.backoffice.orchestrator.plan import PlanStepStatus
from smarter.apps.backoffice.orchestrator.runtime import check_may_run
from smarter.apps.backoffice.orchestrator.supervisor import (
    UNFINISHED,
    cancel_run,
    plan_of,
)
from smarter.apps.backoffice.orchestrator.tasks import queue_execute_orchestration_run
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .const import APP_BUILDER_TEAM_NAME, TEAM_MEMBER_PREFIX
from .signals import app_team_cancelled

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class TeamRefusedError(Exception):
    """
    Raised by :func:`start_run` when the team cannot start.

    The message is written for the LLM. It gives the reason, and says what App Builder should do instead: wait for the
    current run, cancel it, or do the work itself.
    """


def team_orchestrator() -> Optional[Orchestrator]:
    """
    Return the Orchestrator that runs App Builder's team.

    :returns: The Smarter admin's Orchestrator named
        :data:`~smarter.apps.frontoffice.appbuilder.const.APP_BUILDER_TEAM_NAME`, or None if ``manage.py
        initialize_app_builder`` has not been run on this platform.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    return Orchestrator.objects.filter(user_profile=owner, name=APP_BUILDER_TEAM_NAME).first()


def latest_run(prompt_id: Optional[int]) -> Optional[OrchestrationRun]:
    """
    Return the team's most recent run for a conversation.

    :param prompt_id: The id of the project's chat session, or None if the project has no session.
    :returns: The run, regardless of its status, or None if there is none.
    """
    if prompt_id is None:
        return None
    runs = OrchestrationRun.objects.filter(prompt_id=prompt_id, orchestrator__name=APP_BUILDER_TEAM_NAME)
    return runs.order_by("-pk").first()


def is_unfinished(run: Optional[OrchestrationRun]) -> bool:
    """
    Return whether a run is pending, running or waiting for an answer.

    :param run: The run, or None.
    :returns: True if the run is unfinished, or False if it has ended or is None.
    """
    return run is not None and run.status in UNFINISHED


def start_run(prompt: Prompt, user_profile: UserProfile, objective: str) -> OrchestrationRun:
    """
    Queue a run of the team for a project.

    :param prompt: The project's chat session.
    :param user_profile: The project's owner, who is charged for the run.
    :param objective: The task that the team must accomplish.
    :returns: The run, which a worker executes.
    :raises TeamRefusedError: If the project already has an unfinished run, or the team cannot run.
    """
    if is_unfinished(latest_run(prompt.pk)):
        raise TeamRefusedError("Your team is still at work on this app. Wait for it, or cancel its run first.")
    orchestrator = team_orchestrator()
    if orchestrator is None:
        logger.error("App Builder has no team. Run manage.py initialize_app_builder.")
        raise TeamRefusedError("This platform has no team yet. Do the work yourself.")
    try:
        check_may_run(orchestrator, user_profile.user)
    except SmarterOrchestratorException as e:
        raise TeamRefusedError(f"The team can't start: {e.message} Do the work yourself.") from e
    return queue_execute_orchestration_run(orchestrator, user_profile, objective, prompt=prompt)


def cancel_latest_run(project_id: int, prompt_id: Optional[int]) -> Optional[OrchestrationRun]:
    """
    Cancel the team's active run in a project, and keep the files that it has written.

    This sends the ``app_team_cancelled`` signal.

    :param project_id: The project's id.
    :param prompt_id: The id of the project's chat session, or None if the project has no session.
    :returns: The cancelled run, or None if the team has no active run.
    """
    run = latest_run(prompt_id)
    if run is None or not cancel_run(run.pk):
        return None
    app_team_cancelled.send(sender=cancel_latest_run, project_id=project_id, run_id=run.pk)
    run.refresh_from_db()
    return run


def member_label(llmclient_name: str) -> str:
    """
    Return the short name of a team member.

    :param llmclient_name: The LLMClient's name, e.g. ``app_builder_writer``.
    :returns: The name without :data:`~smarter.apps.frontoffice.appbuilder.const.TEAM_MEMBER_PREFIX`, e.g. ``writer``.
    """
    return llmclient_name.removeprefix(TEAM_MEMBER_PREFIX)


def run_text(run: Optional[OrchestrationRun]) -> str:
    """
    Describe the state of the team's most recent run, for inclusion in App Builder's prompts.

    :param run: The run, or None if there is none.
    :returns: The run's status and objective, its plan, and its pending question, result or error message.
    """
    if run is None:
        return "It hasn't worked on this app yet."
    lines = [f"Its last run is {run.status}. It was asked: {run.objective}"]
    for step in plan_of(run).steps:
        line = f"- {step.title} ({member_label(step.llmclient)}): {step.status}"
        if step.status == PlanStepStatus.FAILED:
            line = f"{line}. {step.answer}"
        lines.append(line)
    if run.question:
        lines.append(f"It waits for an answer to this question: {run.question}")
    result = run.result.get("text") if isinstance(run.result, dict) else None
    if result:
        lines.append(f"Its result: {result}")
    if run.error_message:
        lines.append(f"Why it ended: {run.error_message}")
    return "\n".join(lines)


def end_runs(session: Prompt) -> list[Prompt]:
    """
    Cancel the team's unfinished runs for a conversation that is about to be deleted.

    :param session: The project's chat session.
    :returns: The chat sessions of the runs' members, which contain parts of the conversation, and which the caller must
        delete.
    """
    for run in OrchestrationRun.objects.filter(prompt=session, status__in=UNFINISHED):
        cancel_run(run.pk)
    steps = OrchestrationStep.objects.filter(run__prompt=session)
    return list(Prompt.objects.filter(pk__in=steps.values("prompt_id")))


__all__ = [
    "TeamRefusedError",
    "cancel_latest_run",
    "end_runs",
    "is_unfinished",
    "latest_run",
    "member_label",
    "run_text",
    "start_run",
    "team_orchestrator",
]
