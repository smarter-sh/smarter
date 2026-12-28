"""
The contract with the web console: the format of everything that App Builder's page sends and receives.

The page is a React application in a repository of its own, so the two sides must agree on the name and the type of
every field. ``contract.py`` defines each request and response as a Pydantic model, from which the web console generates
its TypeScript types. The JSON uses camelCase field names.

**What it provides**

- **The list of the user's apps**: :class:`AppProjectPage`, which contains an :class:`AppProjectRow` for each app.
- **The page of one app**: :class:`AppProjectDetail`, which contains the models of each part of the page, such as
  :class:`AppChat`, :class:`AppManifestItem`, :class:`AppFolder` and :class:`AppTeamRun`.
- **The user's commands**: a model for each request and its result, such as :class:`AppApplyRequest` and
  :class:`AppApplyResult`.

The views in :mod:`smarter.apps.frontoffice.appbuilder.api.web.views` build every response from these models, and
validate every request body against them.

**Changing the contract**

Pydantic adds the docstring of each model, and the ``description`` of each field, to the JSON Schema. Write them for the
developers of API clients, in plain text. After any change, including a change to a docstring:

1. Run ``make app-builder-contract``, which exports the JSON Schema to ``app-builder.schema.json``, in the same
   directory as this module. A unit test fails if the committed schema is out of date.
2. Run ``make api-contract``, because the public API uses some of the models, and ``openapi.json`` contains them.
3. Update the web console's copy of the schema.
"""

import shlex
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, SecretStr, model_validator
from pydantic.json_schema import models_json_schema

from smarter.apps.backoffice.orchestrator.contract.models import (
    OrchestratorApiRunStatus,
)
from smarter.apps.backoffice.orchestrator.models import OrchestrationRun
from smarter.apps.backoffice.orchestrator.plan import PlanStepStatus
from smarter.apps.backoffice.orchestrator.supervisor import plan_of
from smarter.apps.backoffice.provider.models import get_cached_active_provider_for_user
from smarter.apps.core.account.models import User
from smarter.apps.core.drf.cli_commands import (
    API_KEY_PLACEHOLDER,
    cli_check_command,
    cli_configure_command,
    cli_environment_flag,
)
from smarter.apps.frontoffice.appbuilder.architecture.tree import AppArchitecture
from smarter.apps.frontoffice.appbuilder.assistant.base import ManifestResult
from smarter.apps.frontoffice.appbuilder.assistant.tools import MAXIMUM_APPLIED
from smarter.apps.frontoffice.appbuilder.const import ARCHITECTURE_PATH, DESIGN_PATH
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.deboard.differences import AppDifference
from smarter.apps.frontoffice.appbuilder.deboard.removal import AppRemovedItem
from smarter.apps.frontoffice.appbuilder.deboard.state import DeboardPack, PackStep
from smarter.apps.frontoffice.appbuilder.folder.channel import connection_of
from smarter.apps.frontoffice.appbuilder.folder.contract import GitState
from smarter.apps.frontoffice.appbuilder.folder.git import GitCommand
from smarter.apps.frontoffice.appbuilder.live.contract import AppEvent
from smarter.apps.frontoffice.appbuilder.models import (
    AppFile,
    AppProject,
    AppRecord,
    AppSecret,
)
from smarter.apps.frontoffice.appbuilder.models.app_file import (
    MAXIMUM_PATH_LENGTH,
    ManifestState,
)
from smarter.apps.frontoffice.appbuilder.models.app_project import MAXIMUM_NAME_LENGTH
from smarter.apps.frontoffice.appbuilder.models.app_secret import (
    MAXIMUM_SECRET_NAME_LENGTH,
)
from smarter.apps.frontoffice.appbuilder.projects import explains_git, worked_on_at
from smarter.apps.frontoffice.appbuilder.repositories import slug_of
from smarter.apps.frontoffice.appbuilder.secrets import saved_names
from smarter.apps.frontoffice.appbuilder.team import latest_run, member_label
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "app-builder.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("app-builder.schema.json")
"""The ``$id`` of the schema, which identifies it on the web."""

AppRecordKind = Literal["requirement", "decision", "note"]
"""The kinds of record, which match the values of :class:`AppRecord.Kind`."""


AppProjectStatus = Literal["designing", "new", "modified", "applied"]
"""The status of an app, as defined by :class:`AppProjectRow`."""


class AppProjectItem(AppBuilderModel):
    """
    A project as App Builder's page identifies it: its id, its name, what the app does, and when it last changed.

    The API returns an ``AppProjectItem`` when the user creates or renames a project, or deletes the project's
    conversation. It is also the ``project`` field of an ``AppProjectDetail``. The list of projects uses
    ``AppProjectRow``, which adds the status of the app.

    **Fields**

    - ``id``: the hashed id, which every URL of the project contains.
    - ``description``: a sentence or two that App Builder writes once it knows what the app does. Until then it is
      empty.
    - ``updated_at`` and ``worked_on_at``: ``updated_at`` is the time of the last change to the project itself.
      ``worked_on_at`` also takes the conversation into account: it is the time of the last message, if that is later.
      The response to a request that creates or renames a project leaves the conversation out of account.
    """

    id: str = Field(..., description="The project's hashed id, by which the api and the page's url name it.")
    name: str
    description: str = Field(..., description="What the app does, or empty until App Builder has learned it.")
    created_at: datetime
    updated_at: datetime = Field(..., description="When App Builder last changed something in the project.")
    worked_on_at: datetime = Field(
        ..., description="When the person last worked on it: the conversation's last message, or a later change."
    )

    @classmethod
    def from_model(cls, project: AppProject) -> "AppProjectItem":
        """
        Build the item from a project.

        :param project: The project.
        :returns: The item.
        """
        return cls(
            id=project.hashed_id,
            name=project.name,
            description=project.description,
            created_at=project.created_at,
            updated_at=project.updated_at,
            worked_on_at=worked_on_at(project),
        )


class AppProjectRow(AppProjectItem):
    """
    A project as a row in the list of the user's apps, which shows how much of the app is on the platform.

    The list needs the status of every app at once, so the API derives it from the app's manifests and sends no
    manifest. An ``AppProjectRow`` has every field of ``AppProjectItem``, and three more.

    **Fields**

    - ``manifests``: the number of manifests that the app has. Deleted manifests are not counted.
    - ``applied_manifests``: how many of those are on the platform exactly as they are in the project.
    - ``status``: ``designing`` if the app has no manifests yet, ``new`` if none was ever applied, ``applied`` if the
      platform has all of them as they are now, and otherwise ``modified``. An app is also ``modified`` if only some of
      its manifests were applied, or if a manifest was deleted while its resource is still on the platform.
    """

    manifests: int = Field(..., description="How many manifests the app has.")
    applied_manifests: int = Field(..., description="How many of them are on the platform as they are now.")
    status: AppProjectStatus = Field(
        ...,
        description="designing: no manifests yet. new: none was ever applied. modified: something changed since the app "
        "was applied. applied: the platform has the app as it is now.",
    )

    @classmethod
    def from_project(cls, project: AppProject, states: list[ManifestState]) -> "AppProjectRow":
        """
        Build the row from a project.

        :param project: The project.
        :param states: The statuses of the project's manifests.
        :returns: The row.
        """
        item = AppProjectItem.from_model(project)
        present = [state for state in states if state != "deleted"]
        applied = present.count("applied")
        status: AppProjectStatus = "modified"
        if not states:
            status = "designing"
        elif applied == len(states):
            status = "applied"
        elif all(state == "new" for state in states):
            status = "new"
        return cls(**item.model_dump(by_alias=False), manifests=len(present), applied_manifests=applied, status=status)


def project_rows(projects: Iterable[AppProject]) -> list[AppProjectRow]:
    """
    Build the list's rows, retrieving the manifests of all of the projects in a single query.

    :param projects: The projects.
    :returns: One row per project, in the same order.
    """
    listed = list(projects)
    states: dict[int, list[ManifestState]] = {project.pk: [] for project in listed}
    for file in AppFile.objects.filter(project__in=listed).exclude(kind="").select_related("project"):
        state = file.state
        if state is not None:
            states[file.project.pk].append(state)
    return [AppProjectRow.from_project(project, states[project.pk]) for project in listed]


class AppProjectPage(AppBuilderModel):
    """
    The list of the signed-in user's projects, which the App Builder page displays first.

    ``objects`` contains every project that the user owns, in all of their accounts, and the one that they worked on
    last comes first. It is empty if the user has none. Projects of other users are never included, not even for a
    superuser.
    """

    objects: list[AppProjectRow]


class AppRecordItem(AppBuilderModel):
    """
    A requirement, a decision or a note that App Builder recorded about the app, and that still applies.

    App Builder records what it learns during the conversation, so that it neither forgets a requirement nor asks about
    it again. The page shows the records as part of an ``AppProjectDetail``. A record that App Builder has withdrawn is
    not included.

    **Fields**

    - ``key``: a short code, such as ``3f2a91bc``, that identifies the record within its project.
    - ``kind``: ``requirement`` for something that the app must do, ``decision`` for a choice about its design, or
      ``note`` for a conclusion that App Builder reached itself.
    - ``text``: the requirement, decision or note, such as "It never gives medical advice."
    - ``reason``: why, in the user's own terms, or empty if App Builder recorded no reason.
    """

    key: str
    kind: AppRecordKind
    text: str
    reason: str = Field(..., description="Why, or empty.")

    @classmethod
    def from_model(cls, record: AppRecord) -> "AppRecordItem":
        """
        Build the item from a record.

        :param record: The record.
        :returns: The item.
        """
        return cls(
            key=record.key,
            kind=record.kind,  # type: ignore[arg-type]
            text=record.text,
            reason=record.reason,
        )


class AppManifestItem(AppBuilderModel):
    """
    A manifest of the app, with its text, and whether the platform has the resource as the manifest describes it.

    A manifest is a YAML file that declares one resource, such as an LLMClient. Writing the manifest changes nothing on
    the platform until the user applies it, so the two can differ. ``state`` says whether they do.

    **Fields**

    - ``id``: the id of the manifest's file, which is the ``file_id`` of an ``AppEvent`` about the manifest.
    - ``kind`` and ``name``: the SAM kind and the name of the resource, which together identify it on the platform.
    - ``state``: ``new``, ``modified``, ``applied`` or ``deleted``. A ``deleted`` manifest is listed only while its
      resource is still on the platform.
    - ``error``: the reason that the last attempt to apply the manifest failed. It is empty if the attempt succeeded, or
      if the manifest has changed since.
    """

    id: int = Field(..., description="Its file's id, which an AppEvent names.")
    path: str = Field(..., description="Its path in the app's repository.")
    kind: str
    name: str = Field(..., description="The resource's name.")
    content: str = Field(..., description="The manifest, as YAML, or empty for one that was deleted.")
    state: ManifestState = Field(
        ...,
        description="new: never applied. modified: changed since it was applied. applied: as it was applied. "
        "deleted: gone from the app, while its resource is still on the platform.",
    )
    error: str = Field(..., description="Why the last attempt to apply it failed, or empty.")

    @classmethod
    def from_model(cls, file: AppFile) -> Optional["AppManifestItem"]:
        """
        Build the item from a manifest's file.

        :param file: The file.
        :returns: The item, or None if the manifest was deleted without ever having been applied.
        """
        state = file.state
        if state is None:
            return None
        return cls(
            id=file.pk,
            path=file.path,
            kind=file.kind,
            name=file.name,
            content=file.content,
            state=state,
            error=file.apply_error,
        )


class AppApplyRequest(AppBuilderModel):
    """
    The body of a request to apply manifests: the paths of those that the user selected.

    Applying a manifest creates or updates its resource on the platform, as the project's owner. The order of the paths
    doesn't matter, because Smarter applies the manifests in the order of their dependencies. A path that the project no
    longer has is ignored.

    If any of the manifests would replace a resource that the app didn't create, Smarter applies none of them. The
    response is an ``AppApplyResult``.
    """

    manifests: list[str] = Field(
        ...,
        min_length=1,
        max_length=MAXIMUM_APPLIED,
        description="The paths of the manifests that the person agreed to apply, in any order.",
    )


class AppApplyItem(AppBuilderModel):
    """
    The outcome of one manifest that the user asked Smarter to apply: applied, skipped or failed, and why.

    The response to a request to apply manifests contains one ``AppApplyItem`` for each manifest. The page shows them as
    a list, so that the user knows which of the app's resources are on the platform.

    **Fields**

    - ``path``, ``kind`` and ``name``: the manifest's path in the project, and the kind and name of its resource.
    - ``status``: ``applied``, ``skipped`` or ``failed``. A manifest is also ``skipped`` if another one that was
      selected with it would replace a resource that the app didn't create. ``message`` is then empty, and the message
      of the other manifest explains the conflict.
    - ``message``: why the manifest was skipped or failed.
    - ``url``: the workbench page on which the user can try the resource, if it is an LLMClient. It is empty for every
      other kind.
    """

    path: str
    kind: str
    name: str
    status: Literal["applied", "skipped", "failed"]
    message: str = Field(..., description="Why it was skipped or failed, or empty.")
    url: str = Field(..., description="Where the person tries an LLMClient, in the workbench, or empty.")

    @classmethod
    def from_result(cls, result: ManifestResult) -> "AppApplyItem":
        """
        Build the item from the result of applying a manifest.

        :param result: The result.
        :returns: The item.
        """
        return cls(**result.model_dump())


class AppApplyResult(AppBuilderModel):
    """
    The response to a request to apply manifests, with the outcome of each manifest.

    The status of the response is ``200`` even if manifests failed, so a client must check the ``status`` of each item
    in ``results``. The items are in the order in which Smarter applied the manifests. ``results`` is empty if the
    project has none of the requested manifests.
    """

    results: list[AppApplyItem] = Field(..., description="In the order in which they were applied.")


class AppFileItem(AppBuilderModel):
    """
    A file of the app's repository, as an entry in the page's file tree.

    An ``AppFileItem`` contains the path but not the text, because the list includes every file of the project. The page
    requests the text when the user opens the file, and receives an ``AppFileContent``.

    **Fields**

    - ``id``: the file's id, which is the ``file_id`` of an ``AppEvent`` about the file.
    - ``path``: the path from the root of the repository. The page builds the folders of the tree from the paths.
    - ``state``: for a manifest, how it compares with its resource on the platform, with the values of
      ``AppManifestItem``. It is null for any other file. A deleted manifest remains in the list while its resource is
      still on the platform.
    """

    id: int = Field(..., description="Its id, which an AppEvent names.")
    path: str = Field(..., description="Its path in the app's repository, e.g. docs/Design.md.")
    state: Optional[ManifestState] = Field(
        ..., description="How a manifest compares with the platform: see AppManifestItem. Null for any other file."
    )


class AppFileRequest(AppBuilderModel):
    """
    The body of a request to read one file of the app's repository.

    ``path`` is the path of an ``AppFileItem``, such as ``docs/Design.md``. The response is an ``AppFileContent``, or
    ``404`` if the project has no such file or the file was deleted.
    """

    path: str = Field(..., min_length=1, max_length=MAXIMUM_PATH_LENGTH)


class AppFileContent(AppBuilderModel):
    """
    The text of one file of the app's repository, as the project has it now.

    ``path`` repeats the path of the request. ``content`` is the whole text of the file. If a folder on the user's
    computer is connected to the project, the folder may contain a more recent version that has not been synchronized
    yet.
    """

    path: str
    content: str


class AppSecretItem(AppBuilderModel):
    """
    A Secret that the app requires, such as the password of a database, and whether the user has saved its value.

    App Builder requests a Secret by its name during the conversation, and the app's manifests refer to it by the same
    name. The page shows a form for each Secret that is not saved yet. No response ever contains the value.

    **Fields**

    - ``name``: the name of the Secret, such as ``clinic_db_password``.
    - ``description``: what the Secret is for, and where the user finds the value.
    - ``is_saved``: whether the user has a Secret of this name. It is also true if they created the Secret elsewhere,
      before App Builder requested it.
    """

    name: str
    description: str = Field(..., description="What it is for, and where the person finds it.")
    is_saved: bool = Field(..., description="Whether the person has a Secret of this name.")


class AppSecretRequest(AppBuilderModel):
    """
    The body of a request to save the value of a Secret that App Builder requested.

    Smarter encrypts the value, and saves it in a Secret that the user owns. If the user already has a Secret of this
    name, the new value replaces the old one. The value is never logged, returned or sent to an LLM.

    **Fields**

    - ``name``: the name of an ``AppSecretItem``. The response is ``404`` for a Secret that App Builder didn't request.
    - ``secret``: the value. Smarter removes whitespace around it, which is easily copied along with a key, and rejects
      a value that is only whitespace.
    """

    name: str = Field(..., max_length=MAXIMUM_SECRET_NAME_LENGTH)
    # named "secret" because the platform redacts any field with this name when it logs a request body.
    secret: SecretStr = Field(..., min_length=1, max_length=10_000, description="The value, which is saved encrypted.")


class AppLlm(AppBuilderModel):
    """
    The LLM that answers in App Builder's chat, and whom to contact about it.

    The platform's operator chooses one provider and one model for App Builder, and every user of the platform gets the
    same. The page shows them, so that the user knows which LLM reads the conversation. ``AppChat`` contains the
    ``AppLlm``.

    **Fields**

    - ``provider`` and ``model``: the name of the Provider, such as ``openai``, and of its model.
    - ``provider_owner``: the username of the owner of the Provider that answers this user, or empty if the user has no
      active Provider of this name.
    - ``manifest_url``: the page on which the provider and the model can be changed. It is empty for a user who may not
      change them, and the contact fields then tell the user whom to ask.
    - ``contact_name``, ``contact_email`` and ``contact_url``: the platform's technical contact. ``contact_url`` is
      empty if the platform has no contact page.
    """

    provider: str = Field(..., description="The Provider's name, e.g. openai.")
    provider_owner: str = Field(
        ...,
        description="The username of the Provider's owner, or empty if the person has no active Provider of this name.",
    )
    model: str = Field(..., description="The Provider's model.")
    manifest_url: str = Field(
        ..., description="The page on which the person may change it, or empty for a person who may not."
    )
    contact_name: str = Field(..., description="The platform's technical point of contact.")
    contact_email: str
    contact_url: str = Field(..., description="The platform's contact page, or empty.")

    @classmethod
    def from_llmclient(cls, llmclient: LLMClient, user: User) -> "AppLlm":
        """
        Return the LLM that responds to a user's prompts.

        :param llmclient: App Builder's LLMClient.
        :param user: The user, on whose behalf the Provider is resolved, as it is for a prompt.
        :returns: The LLM. The URL of the manifest's page is included only if the user is permitted to edit it.
        """
        name = llmclient.provider or ""
        provider = get_cached_active_provider_for_user(name, user.username)
        owner = provider.user_profile.user.username if provider is not None else ""
        may_change = LLMClient.objects.filter(pk=llmclient.pk).with_ownership_permission_for(user).exists()
        contact_url = smarter_settings.platform_branding_contact_url
        return cls(
            provider=name,
            provider_owner=owner,
            model=llmclient.default_model or "",
            manifest_url=llmclient.manifest_url if may_change else "",
            contact_name=smarter_settings.platform_branding_primary_contact,
            contact_email=smarter_settings.platform_branding_support_email,
            contact_url=str(contact_url) if contact_url else "",
        )


class AppChat(AppBuilderModel):
    """
    What the page's chat needs in order to continue the project's conversation.

    Each project has one conversation, which is a chat session of App Builder's LLMClient. The page sends the user's
    prompts to ``api_url`` with ``session_key``, as it would for any other LLMClient. ``AppProjectDetail`` contains the
    ``AppChat``.

    App Builder also writes without a prompt from the user, for example when its team has finished. ``history_key`` and
    ``is_reporting`` let the page notice this.

    **Fields**

    - ``api_url``: the path of the chat API of App Builder's LLMClient.
    - ``session_key``: the key of the project's chat session. It changes if the user deletes the conversation.
    - ``llm``: the provider and the model that answer.
    - ``history_key``: a number that changes when App Builder or its team has added to the conversation without a prompt
      from the user. If it differs from the previous one, the page reads the conversation again.
    - ``is_reporting``: whether App Builder is writing such a message now.
    """

    api_url: str = Field(..., description="The path of the chat api of App Builder's LLMClient.")
    session_key: str = Field(..., description="The key of the project's own chat session.")
    llm: AppLlm
    history_key: int = Field(
        ...,
        description="Changes when App Builder wrote in the conversation by itself, e.g. to report what its team did, or one of "
        "its team went to work. The page then reads the conversation again.",
    )
    is_reporting: bool = Field(..., description="Whether App Builder writes in the conversation by itself now.")


class AppTeamStep(AppBuilderModel):
    """
    One step in the plan of App Builder's team: a piece of work that one member of the team does.

    The planner divides the team's objective into steps. The page lists them in the order of the plan, as the ``steps``
    of an ``AppTeamRun``, so that the user can follow the progress. The text that a member writes in a step is not
    included.

    **Fields**

    - ``key``: identifies the step within its plan.
    - ``member``: the member that does the step, such as ``writer`` or ``researcher``.
    - ``status``: ``planned``, ``running``, ``succeeded``, ``failed`` or ``cancelled``.
    - ``seconds``: how long the step took. It is null until the step has finished.
    """

    key: str = Field(..., description="The step's own name in the plan.")
    title: str = Field(..., description="What it does, in a few words.")
    member: str = Field(..., description="Who does it, e.g. writer.")
    status: PlanStepStatus
    seconds: Optional[int] = Field(..., description="How long it took, or null until it has finished.")


class AppTeamRun(AppBuilderModel):
    """
    The most recent run of App Builder's team, a group of LLMClients that build the app in the background.

    App Builder starts a run when the user agrees to have the team build all of the app, or a large change to it. The
    run continues while the user talks with App Builder or closes the page. A project has at most one unfinished run at
    a time.

    **Fields**

    - ``status``: ``pending`` until a worker begins, then ``running``. It is ``waiting`` while the team waits for the
      user's answer to ``question``. The other values are final: ``succeeded``, ``failed``, ``cancelled`` and
      ``max_iterations_exceeded``.
    - ``steps``: the plan. It is empty until the planner has written it.
    - ``question``: what the team needs to know from the user. The user answers in the chat, and App Builder passes the
      answer on.
    - ``error``: why the run failed, or empty.
    - ``started_at`` and ``completed_at``: null until the run has started or ended.

    A run that was cancelled or that failed leaves the files that the team had already written in the project.
    """

    id: int
    status: OrchestratorApiRunStatus
    steps: list[AppTeamStep] = Field(..., description="Its plan, which is empty until the planner has written it.")
    question: str = Field(..., description="What it asks the person, while its status is waiting, or empty.")
    error: str = Field(..., description="Why it failed, or empty.")
    started_at: Optional[datetime]
    completed_at: Optional[datetime]

    @classmethod
    def from_model(cls, run: OrchestrationRun) -> "AppTeamRun":
        """
        Build the item from an orchestration run.

        :param run: The run.
        :returns: The item, which omits the messages that the team's members exchanged.
        """
        steps = []
        for step in plan_of(run).steps:
            member = member_label(step.llmclient)
            row = AppTeamStep(key=step.key, title=step.title, member=member, status=step.status, seconds=step.seconds)
            steps.append(row)
        return cls(
            id=run.pk,
            status=run.status,  # type: ignore[arg-type]
            steps=steps,
            question=run.question,
            error=run.error_message or "",
            started_at=run.started_at,
            completed_at=run.completed_at,
        )


class AppGitChange(AppBuilderModel):
    """
    A file in the connected folder that differs from the last commit.

    The page lists the changes, so that the user sees what a commit will contain: Commit always includes all of them.
    ``path`` is the file's path in the folder. ``code`` is the status that ``git status`` reports for the file, for
    example ``M`` for a modified file, ``D`` for a deleted one, or ``??`` for one that git doesn't track yet.
    """

    path: str
    code: str = Field(..., description="git's own letters for it, e.g. M, A, D or ??.")


class AppFolder(AppBuilderModel):
    """
    The folder on the user's computer that is connected to the project, and the state of its git repository.

    The user connects a folder by running ``smarter app connect`` on their computer. While the command runs, Smarter
    keeps the folder and the project synchronized. The page shows the commands that the user must run, and the state of
    the folder once it is connected.

    **Fields**

    - ``is_connected``: whether the command is running now. While it is false, ``computer``, ``branch``, ``changes`` and
      ``conflicts`` are empty, and ``ahead`` and ``behind`` are 0.
    - ``name``: the name of the folder that was connected last. It remains after the folder is disconnected.
    - ``connect_command``, ``configure_command`` and ``check_command``: the commands that connect a folder, save an API
      key on the computer, and show whose key was saved. The user replaces the placeholder in ``configure_command`` with
      a key.
    - ``branch``, ``has_remote`` and ``has_commits``: the current branch, whether the repository has a remote, and
      whether it has any commits.
    - ``ahead`` and ``behind``: the number of commits to push, and to pull.
    - ``changes``: the files that differ from the last commit.
    - ``conflicts``: the paths of files that changed both in the folder and in the project. Smarter changes neither
      version until the user has told App Builder which one to keep.
    """

    is_connected: bool = Field(..., description="Whether smarter app connect runs there now.")
    name: str = Field(..., description="The folder's name, or that of the last one, or empty if there never was one.")
    computer: str
    connect_command: str = Field(..., description="The command that connects a folder.")
    configure_command: str = Field(
        ..., description=f"The command that saves an API key on the computer, with {API_KEY_PLACEHOLDER} for the key."
    )
    check_command: str = Field(..., description="The command that says whose API key was saved.")
    branch: str
    has_remote: bool
    has_commits: bool
    ahead: int = Field(..., description="How many commits aren't pushed.")
    behind: int = Field(..., description="How many commits of the remote repository's aren't pulled.")
    changes: list[AppGitChange]
    conflicts: list[str] = Field(..., description="The files that changed both there and here.")

    @classmethod
    def from_project(cls, project: AppProject) -> "AppFolder":
        """
        Build the item from a project's connected folder.

        :param project: The project.
        :returns: The state of the folder.
        """
        connection = connection_of(project.pk)
        git = connection.git if connection is not None else GitState()
        return cls(
            is_connected=connection is not None,
            name=project.folder_name,
            computer=connection.computer if connection is not None else "",
            connect_command=connect_command(project),
            configure_command=cli_configure_command(project.user_profile.account.account_number or ""),
            check_command=cli_check_command(),
            branch=git.branch,
            has_remote=bool(git.remote),
            has_commits=git.has_commits,
            ahead=git.ahead,
            behind=git.behind,
            changes=[AppGitChange(path=change.path, code=change.code) for change in git.changes],
            conflicts=connection.conflicts if connection is not None else [],
        )


def connect_command(project: AppProject) -> str:
    """
    Return the CLI command that connects a local folder to a project.

    :param project: The project.
    :returns: The command, with the name of the folder that was last connected, or one derived from the app's name.
    """
    folder = project.folder_name or slug_of(project.name)
    return f"smarter app connect {shlex.quote(folder)} --project {project.hashed_id}{cli_environment_flag()}"


class AppGitRequest(AppBuilderModel):
    """
    The body of a request to commit, push or pull in the connected folder.

    The Smarter CLI runs git on the user's computer, so the response is ``409`` while no folder is connected. The
    request counts as the user's approval of the command. A rule on the user's computer that denies the command still
    prevents it.

    **Fields**

    - ``command``: ``commit``, which includes every change in the folder, ``push``, or ``pull``, which only
      fast-forwards: it fails if the local and the remote branch have diverged.
    - ``message``: what the commit is about. It is required for ``commit``, and ignored for the other commands.
    """

    command: GitCommand
    message: str = Field(default="", max_length=1_000, description="What the commit is about.")

    @model_validator(mode="after")
    def commit_needs_message(self) -> "AppGitRequest":
        """
        Verify that a commit has a message.

        :returns: The validated request.
        :raises ValueError: If the command is ``commit`` and the message is empty.
        """
        if self.command == "commit" and not self.message.strip():
            raise ValueError("a commit needs a message")
        return self


class AppGitResult(AppBuilderModel):
    """
    The outcome of a git command that the user started from the page.

    The status of the response is ``200`` even if git failed, so a client must check ``succeeded``.

    **Fields**

    - ``succeeded``: whether the whole command succeeded.
    - ``message``: why it did not, in the user's language, for example that nothing has changed since the last commit.
      It is empty if the command succeeded.
    - ``output``: what git printed. It is empty if Smarter found the problem before it ran git.
    """

    succeeded: bool
    message: str = Field(..., description="Why it didn't succeed, or empty.")
    output: str = Field(..., description="What git printed.")


class AppProjectDetail(AppBuilderModel):
    """
    Everything that the page of one project displays when it opens, except the architecture.

    The page requests an ``AppProjectDetail`` when the user opens a project, and again after an ``AppEvent`` reports a
    change. The first request for a new project also creates the chat session. The live architecture has an endpoint of
    its own, which returns an ``AppArchitecture``.

    **Fields**

    - ``project`` and ``chat``: the project, and what the chat needs to continue the conversation.
    - ``design_path`` and ``design``: the path and the text of the design document. ``design`` is empty until App
      Builder writes the document, although the repository already contains a placeholder from the template.
    - ``records``: the requirements, decisions and notes that still apply.
    - ``files`` and ``manifests``: every file of the repository without its text, and the manifests with theirs.
    - ``architecture_path``: the path of the diagram in the repository. The page displays the live architecture in its
      place.
    - ``secrets``: the Secrets that the app needs, without their values.
    - ``folder``: the folder on the user's computer.
    - ``team``: the last run of App Builder's team, or null if there was none.
    - ``explains_git``: whether to introduce git and GitHub to the user. It is false if the user recently created
      another app.
    """

    project: AppProjectItem
    chat: AppChat
    architecture_path: str = Field(
        ..., description="The path of the picture that the page shows as the live architecture."
    )
    design_path: str = Field(..., description="The design document's path in the app's repository.")
    design: str = Field(..., description="The design document, as markdown, or empty until App Builder writes it.")
    records: list[AppRecordItem] = Field(..., description="The active requirements, decisions and notes, oldest first.")
    files: list[AppFileItem] = Field(..., description="Every file of the app's repository, by path.")
    manifests: list[AppManifestItem] = Field(..., description="The app's manifests, by path.")
    secrets: list[AppSecretItem] = Field(..., description="The Secrets that the app needs, oldest first.")
    folder: AppFolder
    team: Optional[AppTeamRun] = Field(..., description="The team's last run, or null if there was none.")
    explains_git: bool = Field(
        ...,
        description="Whether the page explains git and GitHub: the person hasn't made another app lately.",
    )

    @classmethod
    def from_project(cls, project: AppProject, chat: AppChat) -> "AppProjectDetail":
        """
        Build the response from a project.

        :param project: The project.
        :param chat: The configuration of the project's chat session.
        :returns: The project in full.
        """
        design = AppFile.objects.filter(project=project, path=DESIGN_PATH).first()
        # the template's placeholder document does not describe the app yet.
        has_design = design is not None and not design.is_as_generated
        content = design.content if design is not None and has_design else ""
        active = AppRecord.objects.filter(project=project, status=AppRecord.Status.ACTIVE)
        records = []
        for record in active.order_by("pk"):
            records.append(AppRecordItem.from_model(record))
        manifests = []
        for file in AppFile.objects.filter(project=project).exclude(kind="").order_by("path"):
            manifest = AppManifestItem.from_model(file)
            if manifest is not None:
                manifests.append(manifest)
        run = latest_run(project.prompt_id)  # type: ignore[attr-defined]
        return cls(
            project=AppProjectItem.from_model(project),
            chat=chat,
            architecture_path=ARCHITECTURE_PATH,
            design_path=DESIGN_PATH,
            design=content,
            records=records,
            files=file_items(project),
            manifests=manifests,
            secrets=secret_items(project),
            folder=AppFolder.from_project(project),
            team=AppTeamRun.from_model(run) if run is not None else None,
            explains_git=explains_git(project),
        )


def file_items(project: AppProject) -> list[AppFileItem]:
    """
    Return the files of a project's repository, for the page's file tree.

    :param project: The project.
    :returns: The files, ordered by path, without their contents. A deleted manifest is included for as long as its
        resource remains on the platform.
    """
    items = []
    for file in AppFile.objects.filter(project=project).order_by("path"):
        state = file.state if file.kind else None
        if file.is_deleted and state is None:
            continue
        items.append(AppFileItem(id=file.pk, path=file.path, state=state))
    return items


def secret_items(project: AppProject) -> list[AppSecretItem]:
    """
    Return the Secrets that a project's app requires.

    :param project: The project.
    :returns: The Secrets, in the order in which App Builder requested them.
    """
    requested = list(AppSecret.objects.filter(project=project).order_by("pk"))
    saved = saved_names(project.user_profile, [secret.name for secret in requested])
    items = []
    for secret in requested:
        item = AppSecretItem(name=secret.name, description=secret.description, is_saved=secret.name in saved)
        items.append(item)
    return items


class AppDeboard(AppBuilderModel):
    """
    The state of the archive with which a user takes their app out of Smarter.

    The archive is a zip file that contains the app's repository, a dump of each Database, and the files of each
    FileStore. A worker builds it in the background, and the page requests the ``AppDeboard`` to show the progress. The
    user must have downloaded an archive before they can remove the app from the platform.

    **Fields**

    - ``status``: ``none`` if the user has not requested an archive, or it has expired. Then ``waiting``, ``running``,
      and ``ready`` or ``failed``.
    - ``step``: what the worker is doing: ``comparing``, ``databases``, ``files`` or ``saving``. It is empty before and
      after.
    - ``problem``: why the archive failed, if the user can correct the cause. It is empty for any other failure.
    - ``made_at``: when the copy began. The archive lacks whatever was saved later.
    - ``has_link``: whether the archive can be downloaded. The link expires an hour after the archive is ready, and the
      user then prepares a new one.
    - ``is_downloaded``: whether the user has downloaded it.
    - ``differences``: where the manifests and the resources on the platform don't match.
    - ``databases``, ``file_stores`` and ``left_out``: the Databases and FileStores whose data is in the archive, and
      those that hold no data. Each name includes the kind, such as ``Database clinic``.

    The link itself is not included, because it gives access to all of the app's data. See ``AppDeboardDownload``.
    """

    status: Literal["none", "waiting", "running", "ready", "failed"]
    step: PackStep = Field(..., description="What the worker is doing, or empty.")
    problem: str = Field(..., description="Why it failed, if the person can put it right, or empty.")
    made_at: Optional[datetime] = Field(
        ..., description="When the copy was begun. What was saved since isn't in the file."
    )
    has_link: bool = Field(..., description="Whether the file can be downloaded: its link works for an hour.")
    is_downloaded: bool = Field(..., description="Whether the person downloaded it, so that they may remove the app.")
    file_name: str
    size_bytes: int
    differences: list[AppDifference] = Field(..., description="What the repository and the platform disagree on.")
    databases: list[str] = Field(..., description="The Databases whose data is in the file, e.g. Database clinic.")
    file_stores: list[str] = Field(..., description="The FileStores whose files are in the file.")
    left_out: list[str] = Field(..., description="The Databases and FileStores that hold no data.")

    @classmethod
    def from_pack(cls, pack: Optional[DeboardPack]) -> "AppDeboard":
        """
        Build the item from a project's archive, without its download link.

        :param pack: The archive, or None if none has been requested.
        :returns: The status of the archive.
        """
        if pack is None:
            pack = DeboardPack(pack_id="")
        return cls(
            status=pack.status if pack.pack_id else "none",
            step=pack.step,
            problem=pack.problem,
            made_at=pack.made_at,
            has_link=pack.has_link,
            is_downloaded=pack.is_downloaded,
            file_name=pack.file_name,
            size_bytes=pack.size_bytes,
            differences=pack.differences,
            databases=pack.databases,
            file_stores=pack.file_stores,
            left_out=pack.left_out,
        )


class AppDeboardDownload(AppBuilderModel):
    """
    The link from which the user downloads the archive of their app.

    The API returns an ``AppDeboardDownload`` when the user clicks Download, and records that they have the archive,
    after which they may remove the app. If the archive is not ready, or its link has expired, the response is ``409``.

    ``url`` needs no authentication, and gives access to all of the app's data. Treat it as a password: don't log or
    share it. It expires an hour after the archive was finished.
    """

    url: str


class AppRemovalResult(AppBuilderModel):
    """
    The response to a request to remove an app from the platform, with the outcome of each resource.

    Removing an app deletes the resources that the app created, and keeps the project, its files and its conversation.
    ``results`` contains an ``AppRemovedItem`` for each resource, and is empty if the app has none on the platform.

    The status of the response is ``200`` even if a resource was kept, so a client must check the ``status`` of each
    item. If the user has not downloaded the app's current data, the response is ``409``, and nothing is deleted.
    """

    results: list[AppRemovedItem]


class AppProjectNameRequest(AppBuilderModel):
    """
    The body of a request to create or to rename a project.

    ``name`` is the app's name, of at most 100 characters. It may be empty when a project is created: the project then
    gets a default name, and App Builder chooses a better one once it knows what the app does. A request to rename a
    project requires a name.
    """

    name: str = Field(default="", max_length=MAXIMUM_NAME_LENGTH, description="The app's name.")


class AppProjectDeleted(AppBuilderModel):
    """
    Confirmation that a project was deleted, together with its files and its conversation.

    ``id`` is the hashed id that the project had, with which the page removes it from its list. The resources that the
    app created on the platform still exist: the user removes the app first if they want those deleted too.
    """

    id: str


RESPONSE_MODELS: tuple[type[AppBuilderModel], ...] = (
    AppProjectPage,
    AppProjectDetail,
    AppProjectNameRequest,
    AppProjectDeleted,
    AppSecretRequest,
    AppSecretItem,
    AppFileRequest,
    AppFileContent,
    AppApplyRequest,
    AppApplyResult,
    AppFolder,
    AppGitRequest,
    AppGitResult,
    AppDeboard,
    AppArchitecture,
    AppTeamRun,
    AppDeboardDownload,
    AppRemovalResult,
    AppEvent,
)
"""The request and response models that the published JSON Schema defines."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12), with one definition in ``$defs`` for each model.

    :returns: The schema, which describes the models as they are serialized.
    """
    _, schema = models_json_schema(
        [(model, "serialization") for model in RESPONSE_MODELS],
        title="Smarter App Builder api contract",
        description=(
            "The requests and responses of the web console's App Builder page. Generated from "
            "smarter.apps.frontoffice.appbuilder.api.web.contract; do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, serialized as the contents of ``app-builder.schema.json``.

    :returns: The JSON, indented, with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "AppTeamRun",
    "AppTeamStep",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "AppApplyItem",
    "AppApplyRequest",
    "AppApplyResult",
    "AppArchitecture",
    "AppBuilderModel",
    "AppChat",
    "AppDeboard",
    "AppDeboardDownload",
    "AppEvent",
    "AppFileContent",
    "AppFileItem",
    "AppFileRequest",
    "AppFolder",
    "AppGitChange",
    "AppGitRequest",
    "AppGitResult",
    "AppManifestItem",
    "AppProjectDeleted",
    "AppProjectDetail",
    "AppProjectItem",
    "AppProjectNameRequest",
    "AppProjectPage",
    "AppProjectRow",
    "AppProjectStatus",
    "AppRecordItem",
    "AppRecordKind",
    "AppRemovalResult",
    "AppSecretItem",
    "AppSecretRequest",
    "contract_schema",
    "contract_schema_json",
    "file_items",
    "project_rows",
]
