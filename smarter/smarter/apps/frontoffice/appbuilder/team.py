"""
App Builder's team: the Orchestrator whose LLMClients build a whole app in the background (ADR-052, decision 8).

A project's conversation has one run at a time. The person who talks to App Builder pays for it, and it works in their
project: its members read and write the project's files with App Builder's own tools
(:mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader`).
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

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


class TeamRefusedError(Exception):
    """A run that can't start, with why, as the LLM reads it."""


def team_orchestrator() -> Optional[Orchestrator]:
    """
    Return the team, or None on a platform where ``manage.py initialize_app_builder`` hasn't run.

    :returns: The Smarter admin's Orchestrator named :data:`~.const.APP_BUILDER_TEAM_NAME`.
    """
    owner = smarter_cached_objects.smarter_admin_user_profile
    return Orchestrator.objects.filter(user_profile=owner, name=APP_BUILDER_TEAM_NAME).first()


def latest_run(prompt_id: Optional[int]) -> Optional[OrchestrationRun]:
    """
    Return the team's last run of a conversation.

    :param prompt_id: The id of the project's chat session, or None.
    :returns: The run, whatever became of it, or None if there was none.
    """
    if prompt_id is None:
        return None
    runs = OrchestrationRun.objects.filter(prompt_id=prompt_id, orchestrator__name=APP_BUILDER_TEAM_NAME)
    return runs.order_by("-pk").first()


def is_unfinished(run: Optional[OrchestrationRun]) -> bool:
    """
    Return whether a run is under way, or waits.

    :param run: The run, or None.
    :returns: False for None.
    """
    return run is not None and run.status in UNFINISHED


def start_run(prompt: Prompt, user_profile: UserProfile, objective: str) -> OrchestrationRun:
    """
    Start the team on a project.

    :param prompt: The project's chat session.
    :param user_profile: The project's person, who pays.
    :param objective: What the team is to do.
    :returns: The run, which a worker begins.
    :raises TeamRefusedError: If the team works on the project already, or can't run.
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


def member_label(llmclient_name: str) -> str:
    """
    Return what the team calls one of its members.

    :param llmclient_name: The LLMClient's name, e.g. ``app_builder_writer``.
    :returns: The label, e.g. ``writer``.
    """
    return llmclient_name.removeprefix(TEAM_MEMBER_PREFIX)


def run_text(run: Optional[OrchestrationRun]) -> str:
    """
    Return the state of the team's last run, as App Builder's LLM reads it in every prompt.

    :param run: The run, or None.
    :returns: Its status, its plan, and its question or result.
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
    Cancel the team's work on a conversation that is about to be deleted, and return what it leaves behind.

    :param session: The project's chat session.
    :returns: The members' own chat sessions, which hold parts of the conversation.
    """
    for run in OrchestrationRun.objects.filter(prompt=session, status__in=UNFINISHED):
        cancel_run(run.pk)
    steps = OrchestrationStep.objects.filter(run__prompt=session)
    return list(Prompt.objects.filter(pk__in=steps.values("prompt_id")))


__all__ = [
    "TeamRefusedError",
    "end_runs",
    "is_unfinished",
    "latest_run",
    "member_label",
    "run_text",
    "start_run",
    "team_orchestrator",
]
