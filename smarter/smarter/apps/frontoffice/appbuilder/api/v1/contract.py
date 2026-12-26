"""
The contract of the public API: the format on which programs outside the platform rely.

The models are part of the platform's OpenAPI document, and of its compatibility promise: a released field is neither
renamed nor removed. The JSON uses camelCase field names.

**Where the models are defined**

The web console's API has its own contract, in :mod:`smarter.apps.frontoffice.appbuilder.api.web.contract`. Some of its
models contain details that only the console's page needs, such as the commands that connect a folder. ``contract.py``
defines a separate model in place of each of these:

- :class:`AppBuilderApiProject` is a project in the list of the user's projects.
- :class:`AppBuilderApiProjectDetail` is a project in detail, and contains an :class:`AppBuilderApiChat`, the
  :class:`AppBuilderApiManifest` of each manifest, and an :class:`AppBuilderApiFolder`.

For everything else, the public API uses the models of the web console's contract. A change to one of those models
therefore also changes the public API. :data:`APP_BUILDER_API_MODELS` lists the models of the public API, so that such a
change appears in ``openapi.json``.
"""

from datetime import datetime
from typing import Optional

from django.urls import reverse
from pydantic import BaseModel, Field

from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    AppApplyRequest,
    AppApplyResult,
    AppFileContent,
    AppFileItem,
    AppProjectNameRequest,
    AppProjectRow,
    AppProjectStatus,
    AppSecretItem,
    AppSecretRequest,
    AppTeamRun,
    file_items,
    project_rows,
    secret_items,
)
from smarter.apps.frontoffice.appbuilder.chats import ProjectChat
from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH
from smarter.apps.frontoffice.appbuilder.contract_base import AppBuilderModel
from smarter.apps.frontoffice.appbuilder.folder.channel import connection_of
from smarter.apps.frontoffice.appbuilder.live.contract import AppEvent
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.models.app_file import ManifestState
from smarter.apps.frontoffice.appbuilder.team import latest_run
from smarter.apps.frontoffice.appbuilder.urls import AppBuilderReverseNames


class AppBuilderApiProject(AppBuilderModel):
    """An App Builder project."""

    id: str = Field(..., description="The project's hashed id.")
    name: str
    description: str = Field(..., description="What the app does, or empty until App Builder has learned it.")
    status: AppProjectStatus = Field(
        ...,
        description="designing: no manifests yet. new: none was ever applied. modified: something changed since the app "
        "was applied. applied: the platform has the app as it is now.",
    )
    created_at: datetime
    updated_at: datetime = Field(..., description="When something in the project last changed.")
    worked_on_at: datetime = Field(
        ..., description="The time of the conversation's last message, or of a later change to the project."
    )
    console_path: str = Field(..., description="The path of the project's page in the platform's web console.")

    @classmethod
    def from_row(cls, row: AppProjectRow) -> "AppBuilderApiProject":
        """
        Build the item from a row of the web console's list.

        :param row: The row.
        :returns: The item.
        """
        name = f"{AppBuilderReverseNames.namespace}:{AppBuilderReverseNames.project}"
        return cls(
            id=row.id,
            name=row.name,
            description=row.description,
            status=row.status,
            created_at=row.created_at,
            updated_at=row.updated_at,
            worked_on_at=row.worked_on_at,
            console_path=reverse(name, kwargs={"hashed_id": row.id}),
        )

    @classmethod
    def from_project(cls, project: AppProject) -> "AppBuilderApiProject":
        """
        Build the item from a project.

        :param project: The project.
        :returns: The item.
        """
        return cls.from_row(project_rows([project])[0])


class AppBuilderApiChat(AppBuilderModel):
    """The project's conversation, which a client continues with the chat API."""

    api_path: str = Field(
        ...,
        description="The path of the chat API of App Builder's LLMClient, e.g. /api/v1/llm-clients/rMTAwx/. Append "
        "config/ or prompt/ to it, and authenticate with the same API key.",
    )
    session_key: str = Field(..., description="The key of the project's own chat session.")
    history_key: int = Field(
        ...,
        description="Changes when App Builder, or its team, adds to the conversation without a prompt from the user. Read "
        "the conversation again when it does.",
    )
    is_reporting: bool = Field(
        ..., description="Whether App Builder is writing in the conversation without a prompt from the user."
    )


class AppBuilderApiManifest(AppBuilderModel):
    """A manifest of the app, with its status relative to the resource on the platform."""

    id: int = Field(..., description="The id of its file, to which an event refers.")
    path: str = Field(..., description="Its path in the app's repository.")
    kind: str
    name: str = Field(..., description="The resource's name.")
    state: ManifestState = Field(
        ...,
        description="new: never applied. modified: changed since it was applied. applied: as it was applied. "
        "deleted: gone from the app, while its resource is still on the platform.",
    )
    error: str = Field(..., description="Why the last attempt to apply it failed, or empty.")


class AppBuilderApiFolder(AppBuilderModel):
    """The folder on the user's computer that smarter app connect connects to the project."""

    is_connected: bool
    name: str = Field(..., description="The name of the folder that was connected last, or empty if there was none.")
    computer: str = Field(..., description="The name of the computer, or empty while no folder is connected.")
    conflicts: list[str] = Field(..., description="The paths of the files that changed both there and on the platform.")

    @classmethod
    def from_project(cls, project: AppProject) -> "AppBuilderApiFolder":
        """
        Build the item from a project.

        :param project: The project.
        :returns: The state of the project's folder.
        """
        connection = connection_of(project.pk)
        if connection is None:
            return cls(is_connected=False, name=project.folder_name, computer="", conflicts=[])
        return cls(
            is_connected=True,
            name=project.folder_name,
            computer=connection.computer,
            conflicts=connection.conflicts,
        )


class AppBuilderApiProjectDetail(AppBuilderModel):
    """An App Builder project, with the state of its conversation, files, Secrets, folder and team."""

    project: AppBuilderApiProject
    chat: AppBuilderApiChat
    design_path: str = Field(..., description="The path of the design document in the app's repository.")
    files: list[AppFileItem] = Field(..., description="The files of the app's repository, by path.")
    manifests: list[AppBuilderApiManifest] = Field(..., description="The app's manifests, by path.")
    secrets: list[AppSecretItem] = Field(..., description="The Secrets that the app requires, oldest first.")
    folder: AppBuilderApiFolder
    team: Optional[AppTeamRun] = Field(..., description="The most recent run of App Builder's team, or null.")

    @classmethod
    def from_project(cls, project: AppProject, chat: ProjectChat) -> "AppBuilderApiProjectDetail":
        """
        Build the response from a project.

        :param project: The project.
        :param chat: The project's conversation.
        :returns: The project in detail.
        """
        run = latest_run(project.prompt_id)  # type: ignore[attr-defined]
        return cls(
            project=AppBuilderApiProject.from_project(project),
            chat=AppBuilderApiChat(
                api_path=chat.api_path,
                session_key=chat.session_key,
                history_key=chat.history_key,
                is_reporting=chat.is_reporting,
            ),
            design_path=DESIGN_PATH,
            files=file_items(project),
            manifests=manifest_items(project),
            secrets=secret_items(project),
            folder=AppBuilderApiFolder.from_project(project),
            team=AppTeamRun.from_model(run) if run is not None else None,
        )


def manifest_items(project: AppProject) -> list[AppBuilderApiManifest]:
    """
    Return the manifests of a project.

    :param project: The project.
    :returns: The manifests, ordered by path, without their text. A deleted manifest is included for as long as its
        resource remains on the platform.
    """
    items = []
    for file in AppFile.objects.filter(project=project).exclude(kind="").order_by("path"):
        state = file.state
        if state is None:
            continue
        item = AppBuilderApiManifest(
            id=file.pk,
            path=file.path,
            kind=file.kind,
            name=file.name,
            state=state,
            error=file.apply_error,
        )
        items.append(item)
    return items


APP_BUILDER_API_MODELS: tuple[type[BaseModel], ...] = (
    AppBuilderApiProject,
    AppBuilderApiProjectDetail,
    AppProjectNameRequest,
    AppFileContent,
    AppSecretRequest,
    AppSecretItem,
    AppApplyRequest,
    AppApplyResult,
    AppTeamRun,
    AppEvent,
)
"""The request and response models of the public API, which the OpenAPI document defines."""

__all__ = [
    "APP_BUILDER_API_MODELS",
    "AppBuilderApiChat",
    "AppBuilderApiFolder",
    "AppBuilderApiManifest",
    "AppBuilderApiProject",
    "AppBuilderApiProjectDetail",
    "manifest_items",
]
