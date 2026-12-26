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

AppRecordKind = Literal["requirement", "decision", "note"]
"""The kinds of record, which match the values of :class:`AppRecord.Kind`."""


AppProjectStatus = Literal["designing", "new", "modified", "applied"]
"""The status of an app, as defined by :class:`AppProjectRow`."""


class AppProjectItem(AppBuilderModel):
    """A project, as it appears in the App Builder page."""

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
    """A project, as a row in the list of the user's apps."""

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
    """The authenticated user's projects, ordered by most recent activity."""

    objects: list[AppProjectRow]


class AppRecordItem(AppBuilderModel):
    """An active requirement, decision or note recorded in the project."""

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
    """A manifest of the app, with its status relative to the resource on the platform."""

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
    """The request body for applying a selection of the app's manifests."""

    manifests: list[str] = Field(
        ...,
        min_length=1,
        max_length=MAXIMUM_APPLIED,
        description="The paths of the manifests that the person agreed to apply, in any order.",
    )


class AppApplyItem(AppBuilderModel):
    """The outcome of applying a single manifest."""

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
    """The response to a request to apply manifests."""

    results: list[AppApplyItem] = Field(..., description="In the order in which they were applied.")


class AppFileItem(AppBuilderModel):
    """A file in the app's repository, as it appears in the page's file tree."""

    id: int = Field(..., description="Its id, which an AppEvent names.")
    path: str = Field(..., description="Its path in the app's repository, e.g. docs/Design.md.")
    state: Optional[ManifestState] = Field(
        ..., description="How a manifest compares with the platform: see AppManifestItem. Null for any other file."
    )


class AppFileRequest(AppBuilderModel):
    """The request body for reading one of the app's files."""

    path: str = Field(..., min_length=1, max_length=MAXIMUM_PATH_LENGTH)


class AppFileContent(AppBuilderModel):
    """A file in the app's repository, including its contents."""

    path: str
    content: str


class AppSecretItem(AppBuilderModel):
    """A Secret that the app requires.

    The value of the Secret is never included.
    """

    name: str
    description: str = Field(..., description="What it is for, and where the person finds it.")
    is_saved: bool = Field(..., description="Whether the person has a Secret of this name.")


class AppSecretRequest(AppBuilderModel):
    """The request body for saving the value of a Secret."""

    name: str = Field(..., max_length=MAXIMUM_SECRET_NAME_LENGTH)
    # named "secret" because the platform redacts any field with this name when it logs a request body.
    secret: SecretStr = Field(..., min_length=1, max_length=10_000, description="The value, which is saved encrypted.")


class AppLlm(AppBuilderModel):
    """The LLM that powers App Builder's chat, which is configured once for the whole platform."""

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
    """The configuration that Smarter Chat requires to resume the project's conversation."""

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
    """A step in the team's plan."""

    key: str = Field(..., description="The step's own name in the plan.")
    title: str = Field(..., description="What it does, in a few words.")
    member: str = Field(..., description="Who does it, e.g. writer.")
    status: PlanStepStatus
    seconds: Optional[int] = Field(..., description="How long it took, or null until it has finished.")


class AppTeamRun(AppBuilderModel):
    """The most recent run of App Builder's team, which works in the background."""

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
    """A file in the connected folder that has uncommitted changes."""

    path: str
    code: str = Field(..., description="git's own letters for it, e.g. M, A, D or ??.")


class AppFolder(AppBuilderModel):
    """The state of the folder on the user's computer that is connected to the project."""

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
    """The request body for running a git command in the connected folder."""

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
    """The outcome of a git command."""

    succeeded: bool
    message: str = Field(..., description="Why it didn't succeed, or empty.")
    output: str = Field(..., description="What git printed.")


class AppProjectDetail(AppBuilderModel):
    """A project in full, with its conversation, its files and everything that App Builder has recorded."""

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
    """The status of the archive with which a user exports an app from Smarter."""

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
    """The link for downloading the archive."""

    url: str


class AppRemovalResult(AppBuilderModel):
    """The outcome of removing an app's resources from the platform."""

    results: list[AppRemovedItem]


class AppProjectNameRequest(AppBuilderModel):
    """The request body for creating or renaming a project."""

    name: str = Field(default="", max_length=MAXIMUM_NAME_LENGTH, description="The app's name.")


class AppProjectDeleted(AppBuilderModel):
    """The response to a request to delete a project."""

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
    """Return the contract's JSON Schema (draft 2020-12), with one definition in ``$defs`` for each model."""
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
    """Return the contract's JSON Schema, serialized as the contents of ``app-builder.schema.json``."""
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
