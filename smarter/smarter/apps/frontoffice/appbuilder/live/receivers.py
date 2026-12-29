"""
From signal to event: how changes on the server become notifications in the browser.

App Builder and other Smarter apps send Django signals when something happens to a user's app. ``receivers.py`` receives
the signals that matter to App Builder's page, converts each into an
:class:`~smarter.apps.frontoffice.appbuilder.live.contract.AppEvent`, and publishes the event to the stream of the
project.

**Which signals become events**

- **App Builder's own signals.** :data:`ANNOUNCEMENTS` lists them, with the event that each one produces.
- **The signals of the team's run**, from the Orchestrator. :data:`RUN_ANNOUNCEMENTS` lists them.
- **The tool calls of the team's members**, from :func:`team_tool_requested`. The event names only the category of the
  work, such as ``writing``.
- **The responses that App Builder writes without a prompt from the user**, from :func:`platform_turn`.
- **The changes to an applied resource**, from :func:`resource_saved`. For example, Smarter verifies the DNS record of
  an LLMClient.

Every other signal remains internal to the server. To forward another of App Builder's signals, add it to
:data:`ANNOUNCEMENTS`.

**How it works**

:func:`connect` connects the receivers to their signals when Django starts. A receiver runs in the process that sent the
signal, often a Celery worker, whereas the browser is connected to a web server. :func:`announce` therefore publishes
the event through Redis, which delivers it to the web server (see :mod:`smarter.lib.django.http.event_stream`).

:func:`announce` publishes an event only after the current database transaction commits. A page that requests the
project in response to the event is therefore guaranteed to receive the change, and a transaction that is rolled back
produces no event.

**Privacy**

An event contains only identifiers and statuses. The signal of a tool call includes the arguments that the LLM wrote,
and :func:`team_tool_requested` never forwards them.
"""

import functools
from typing import Any, NamedTuple, Optional

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import Signal

from smarter.apps.backoffice.harness.signals import llm_tool_requested
from smarter.apps.backoffice.orchestrator import signals as orchestrator_signals
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestrationStep,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.signals import platform_turn_changed
from smarter.apps.backoffice.storage.models import Database, DatabaseScript, FileStore
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder import signals
from smarter.apps.frontoffice.appbuilder.assistant import tools
from smarter.apps.frontoffice.appbuilder.const import TEAM_MEMBER_PREFIX
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.team import member_label
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType

from .contract import (
    AppEvent,
    AppEventKind,
    AppEventStatus,
    AppTeamActivity,
    project_events,
)


class Announcement(NamedTuple):
    """
    One of App Builder's signals, and the event that it produces.

    :data:`ANNOUNCEMENTS` contains one :class:`Announcement` for each signal, from which :func:`receiver_of` creates the
    receiver. The signal must have a ``project_id`` argument.
    """

    signal: Signal
    kind: AppEventKind
    status: AppEventStatus = "changed"


ANNOUNCEMENTS = (
    Announcement(signals.app_renamed, "app"),
    Announcement(signals.app_session_forgotten, "chat"),
    Announcement(signals.app_repository_initiated, "files", "started"),
    Announcement(signals.app_repository_succeeded, "files", "succeeded"),
    Announcement(signals.app_repository_failed, "files", "failed"),
    Announcement(signals.app_file_saved, "files"),
    Announcement(signals.app_file_deleted, "files"),
    Announcement(signals.app_manifests_changed, "architecture"),
    Announcement(signals.app_architecture_drawn, "architecture"),
    Announcement(signals.app_secret_requested, "secrets", "started"),
    Announcement(signals.app_secret_saved, "secrets"),
    Announcement(signals.app_record_saved, "records"),
    Announcement(signals.app_record_withdrawn, "records"),
    Announcement(signals.app_folder_connected, "folder", "started"),
    Announcement(signals.app_folder_disconnected, "folder"),
    Announcement(signals.app_folder_changed, "folder"),
    Announcement(signals.app_folder_conflicted, "folder", "failed"),
    Announcement(signals.app_git_initiated, "folder", "started"),
    Announcement(signals.app_git_succeeded, "folder", "succeeded"),
    Announcement(signals.app_git_failed, "folder", "failed"),
    Announcement(signals.app_deboard_initiated, "deboard", "started"),
    Announcement(signals.app_deboard_succeeded, "deboard", "succeeded"),
    Announcement(signals.app_deboard_failed, "deboard", "failed"),
    Announcement(signals.app_deboard_downloaded, "deboard"),
    Announcement(signals.app_removal_succeeded, "architecture"),
    Announcement(signals.app_removal_failed, "architecture"),
)
"""The App Builder signals that are forwarded to the page.

:data:`~smarter.apps.frontoffice.appbuilder.signals.app_apply_recorded` is handled separately, by :func:`apply_recorded`.
"""

RUN_ANNOUNCEMENTS: tuple[tuple[Signal, AppEventStatus], ...] = (
    (orchestrator_signals.orchestration_run_queued, "started"),
    (orchestrator_signals.orchestration_run_started, "started"),
    (orchestrator_signals.orchestration_plan_changed, "changed"),
    # also covers the planner's own steps, which are not part of the plan.
    (orchestrator_signals.orchestration_step_started, "changed"),
    (orchestrator_signals.orchestration_run_waiting, "changed"),
    (orchestrator_signals.orchestration_run_answered, "changed"),
    (orchestrator_signals.orchestration_run_finished, "changed"),
)
"""The Orchestrator signals that produce ``team`` events, and the status of each event.

Each has a ``run`` argument.
"""

KINDS_THAT_CHANGE: dict[type, str] = {
    LLMClient: SAMKinds.LLM_CLIENT.value,
    Database: SAMKinds.DATABASE.value,
    FileStore: SAMKinds.FILE_STORE.value,
}
"""The resources whose status can change after they are applied, e.g. while an LLMClient is being deployed."""


ACTIVITIES: dict[str, AppTeamActivity] = {
    tools.OPEN_SKILL: "reading",
    tools.READ_FILE: "reading",
    tools.SEARCH_REFERENCES: "researching",
    tools.READ_REFERENCE: "researching",
    tools.EXAMPLE_MANIFESTS: "researching",
    tools.WRITE_MANIFEST: "writing",
    tools.EDIT_MANIFEST: "writing",
    tools.EDIT_DESIGN: "designing",
    tools.DATABASE_STATUS: "checking",
}
"""The category of work that each of App Builder's tools represents.

Any other tool, such as one provided by an MCP server, is reported as ``working``.
"""


def announce(project_id: int, event: AppEvent) -> None:
    """
    Publish an event to a project's stream after the current database transaction commits.

    :param project_id: The project's id.
    :param event: The event to publish.
    """
    send = functools.partial(project_events.publish, str(project_id), event.model_dump_json())
    transaction.on_commit(send, robust=True)


def project_of_session(session_id: Optional[int]) -> Optional[int]:
    """
    Return the id of the project that a chat session belongs to.

    :param session_id: The id of the session's Prompt, or None.
    :returns: The project's id, or None if the session does not belong to an App Builder project.
    """
    if session_id is None:
        return None
    return AppProject.objects.filter(prompt_id=session_id).values_list("pk", flat=True).first()


def receiver_of(announcement: Announcement) -> Any:
    """
    Create the receiver for one of App Builder's signals.

    The event's kind comes from the announcement. Some of these signals have an unrelated ``kind`` argument, which is
    ignored.

    :param announcement: The signal, and the event that it produces.
    :returns: The receiver function.
    """

    def receive(sender: Any, project_id: int, **kwargs: Any) -> None:
        """
        Publish the announcement's event to the project's page.

        :param sender: The sender of the signal.
        :param project_id: The id of the project.
        :param kwargs: Additional signal arguments, of which only ``file_id`` is used.
        """
        file_id = kwargs.get("file_id")
        announce(project_id, AppEvent(kind=announcement.kind, status=announcement.status, file_id=file_id))

    return receive


def run_receiver_of(status: AppEventStatus) -> Any:
    """
    Create the receiver for one of the Orchestrator's signals.

    :param status: The status of the event.
    :returns: The receiver function, which ignores runs that do not belong to an App Builder project.
    """

    def receive(sender: Any, run: OrchestrationRun, **kwargs: Any) -> None:
        """
        Publish the event of a team's run to the project's page.

        :param sender: The sender of the signal.
        :param run: The run of the Orchestrator.
        :param kwargs: Additional signal arguments, which are ignored.
        """
        project_id = project_of_session(run.prompt_id)  # type: ignore[attr-defined]
        if project_id is not None:
            announce(project_id, AppEvent(kind="team", status=status))

    return receive


def apply_recorded(sender: Any, project_id: int, file_id: int, is_applied: bool, **kwargs: Any) -> None:
    """
    Publish the outcome of applying a manifest.

    :param sender: The sender of the signal.
    :param project_id: The project's id.
    :param file_id: The id of the manifest's file.
    :param is_applied: True if the manifest was applied successfully.
    :param kwargs: Other signal arguments (unused).
    """
    status: AppEventStatus = "succeeded" if is_applied else "failed"
    announce(project_id, AppEvent(kind="manifest", status=status, file_id=file_id))


def team_tool_requested(
    sender: Any, tool_call: SmarterDictType, prompt: Optional[Prompt] = None, **kwargs: Any
) -> None:
    """
    Publish a team member's activity when its LLM calls a tool.

    The signal is sent for every tool call on the platform, so calls from other LLMClients are filtered out. It includes
    the arguments of the call, which are never forwarded to the browser.

    :param sender: The sender of the signal.
    :param tool_call: The tool call that the LLM requested.
    :param prompt: The prompt that made the call, or None.
    :param kwargs: Other signal arguments (unused).
    """
    if prompt is None or prompt.llmclient is None:
        return
    # most prompts belong to other LLMClients, so check the name before querying the database.
    name = str(prompt.llmclient.name)
    if not name.startswith(TEAM_MEMBER_PREFIX):
        return
    steps = OrchestrationStep.objects.filter(prompt_id=prompt.pk, status=OrchestrationStep.StepStatus.RUNNING)
    session_id = steps.values_list("run__prompt_id", flat=True).first()
    project_id = project_of_session(session_id)
    if project_id is None:
        return
    activity = ACTIVITIES.get(tool_call["function"]["name"], "working")
    event = AppEvent(kind="activity", status="started", member=member_label(name), activity=activity)
    announce(project_id, event)


def platform_turn(sender: Any, session_id: int, is_answering: bool, **kwargs: Any) -> None:
    """
    Publish the start or end of a response that App Builder writes without being prompted by the user.

    :param sender: The sender of the signal.
    :param session_id: The id of the session's Prompt.
    :param is_answering: True if App Builder is starting to respond, or False if it has finished.
    :param kwargs: Other signal arguments (unused).
    """
    project_id = project_of_session(session_id)
    if project_id is not None:
        announce(project_id, AppEvent(kind="chat", status="started" if is_answering else "succeeded"))


def resource_saved(sender: type, instance: Any, **kwargs: Any) -> None:
    """
    Notify every project that contains a resource when it changes, e.g. when an LLMClient's DNS record is verified.

    :param sender: The model class.
    :param instance: The LLMClient, Database, FileStore or DatabaseScript that was saved.
    :param kwargs: Other signal arguments (unused).
    """
    resource = instance.database if isinstance(instance, DatabaseScript) else instance
    files = AppFile.objects.filter(
        kind=KINDS_THAT_CHANGE[type(resource)],
        name=resource.name,
        project__user_profile_id=resource.user_profile_id,
    )
    for project_id in set(files.values_list("project_id", flat=True)):
        announce(project_id, AppEvent(kind="architecture", status="changed"))


def connect() -> None:
    """
    Connect all of the receivers to their signals.

    Each connection has a ``dispatch_uid``, so calling this function again does not create duplicates.
    """
    for announcement in ANNOUNCEMENTS:
        # weak=False, because nothing else holds a reference to the receiver, which would be garbage-collected.
        announcement.signal.connect(receiver_of(announcement), weak=False, dispatch_uid="app_builder_live")
    for signal, status in RUN_ANNOUNCEMENTS:
        signal.connect(run_receiver_of(status), weak=False, dispatch_uid="app_builder_live")
    signals.app_apply_recorded.connect(apply_recorded, dispatch_uid="app_builder_live")
    llm_tool_requested.connect(team_tool_requested, dispatch_uid="app_builder_live")
    platform_turn_changed.connect(platform_turn, dispatch_uid="app_builder_live")
    for model in (LLMClient, Database, FileStore, DatabaseScript):
        post_save.connect(resource_saved, sender=model, dispatch_uid="app_builder_live")


connect()

__all__ = [
    "ACTIVITIES",
    "ANNOUNCEMENTS",
    "KINDS_THAT_CHANGE",
    "RUN_ANNOUNCEMENTS",
    "announce",
    "connect",
    "project_of_session",
]
