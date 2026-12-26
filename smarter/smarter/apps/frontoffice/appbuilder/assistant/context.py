"""
The state of the project that a prompt works on, as presented to App Builder's LLM.

The end of the system prompt describes the project: its guidance, its design document, its active requirements,
decisions and notes, and the status of its manifests and Secrets. The LLM therefore has this information regardless of
the length of the conversation, even after older messages have been compacted (ADR-051).

:class:`ProjectContext` holds this state in memory for the duration of a prompt. A tool call updates it immediately and
queues a task that saves the change to the database, so a later tool call in the same prompt always reads what an
earlier one wrote.
"""

import datetime
from dataclasses import dataclass, field
from typing import Optional

from django.utils import timezone

from smarter.apps.core.account.models import UserProfile
from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH, PERMISSIONS_PATH
from smarter.apps.frontoffice.appbuilder.models import (
    AppFile,
    AppProject,
    AppRecord,
    AppSecret,
)
from smarter.apps.frontoffice.appbuilder.models.app_file import (
    ManifestState,
    manifest_state,
)
from smarter.apps.frontoffice.appbuilder.projects import explains_git
from smarter.apps.frontoffice.appbuilder.secrets import saved_names
from smarter.apps.frontoffice.appbuilder.team import latest_run, run_text

from .extensions import NO_EXTENSIONS, extensions_text
from .folder import NO_FOLDER, ConnectedFolder
from .guidance import NOT_READY, Guidance
from .permissions import Decision, FileTool
from .references import index_text

PROJECT_MARKER = "# The project that you are working on"
"""The heading of the project's section of the system prompt.

It also identifies the section, so that each prompt replaces the previous version of it.
"""

NO_DESIGN = "(Nothing is written yet.)"
"""The placeholder that the LLM receives when the design document is empty."""


TEMPLATE_DESIGN = "(This is still the template's. Nothing is written about the app yet.)"
"""The note that precedes a design document that is unchanged since the template generated it."""


EXPLAIN_GIT = (
    "The person hasn't made an app before, or not for a long time, so assume that git and GitHub are new to them. Once "
    "you both know what the app is for, tell them, in a few plain sentences, that the app is a folder of files kept in a "
    "git repository, what git and GitHub each do for them, and that setting up a repository is part of making an app. "
    "Point them to the guide, which the git icon at the left edge of the page opens, ask whether they have a GitHub "
    "account, and help them one step at a time. Explain it once: if you already did in this conversation, don't repeat it."
)
"""The instructions about git for a user who may be unfamiliar with it."""

GIT_IS_KNOWN = "The person has made another app lately, so don't explain git or GitHub unless they ask."
"""The instructions about git for a user who has recently created another app."""


@dataclass
class ProjectRecord:
    """An active requirement, decision or note of the project."""

    kind: str
    text: str
    reason: str


@dataclass
class ProjectFile:
    """The in-memory copy of a project file."""

    content: str
    written_at: datetime.datetime
    kind: str = ""
    """The manifest's kind, or an empty string if the file is not a manifest."""

    name: str = ""
    """The name of the resource that the manifest declares, or an empty string if the file is not a manifest."""

    is_deleted: bool = False
    is_as_generated: bool = False
    """Whether the file is unchanged since the template generated it."""

    applied_digest: str = ""
    apply_error: str = ""

    @classmethod
    def from_model(cls, file: AppFile) -> "ProjectFile":
        """
        Create a copy of a file from its database row.

        :param file: The row.
        :returns: The copy.
        """
        return cls(
            content=file.content,
            written_at=file.written_at,
            kind=file.kind,
            name=file.name,
            is_deleted=file.is_deleted,
            is_as_generated=file.is_as_generated,
            applied_digest=file.applied_digest,
            apply_error=file.apply_error,
        )

    @property
    def state(self) -> Optional[ManifestState]:
        """The manifest's state relative to the version that was last applied."""
        return manifest_state(self.content, self.applied_digest, self.is_deleted)


@dataclass
class ProjectContext:
    """The in-memory state of a project for the duration of a prompt."""

    project_id: int
    prompt_id: int
    user_profile: UserProfile
    """The project's owner, in the project's account."""

    name: str
    description: str
    files: dict[str, ProjectFile] = field(default_factory=dict)
    """The project's files, keyed by path, including those that have been deleted."""

    guidance: Guidance = field(default_factory=Guidance)
    secrets: dict[str, bool] = field(default_factory=dict)
    """The Secrets that App Builder has requested, keyed by name, and whether the user has saved each of them."""

    records: dict[str, ProjectRecord] = field(default_factory=dict)
    """The active requirements, decisions and notes, keyed by record key, from oldest to newest."""

    extensions: str = NO_EXTENSIONS
    """The Extensions that are available to the user's account, one per line."""

    folder: Optional[ConnectedFolder] = None
    """The user's connected folder, or None."""

    explains_git: bool = False
    """Whether to include the instructions for explaining git and GitHub to the user."""

    team: str = ""
    """A description of the most recent run of App Builder's team."""

    last_write: datetime.datetime = field(default_factory=timezone.now)
    """The timestamp of the prompt's most recent write."""

    @classmethod
    def from_project(cls, project: AppProject, prompt_id: int) -> "ProjectContext":
        """
        Load a project from the database.

        :param project: The project.
        :param prompt_id: The id of the project's chat session.
        :returns: The project's state at the start of the prompt.
        """
        files = {}
        for file in AppFile.objects.filter(project=project).order_by("path"):
            files[file.path] = ProjectFile.from_model(file)
        generated = {path: file.content for path, file in files.items() if file.is_as_generated}
        permissions = files.get(PERMISSIONS_PATH)
        if permissions is not None:
            # unlike the other guidance, the permission rules belong to the user, so their modifications are honored.
            generated[PERMISSIONS_PATH] = permissions.content
        names = list(AppSecret.objects.filter(project=project).order_by("pk").values_list("name", flat=True))
        saved = saved_names(project.user_profile, names)
        records = {}
        rows = AppRecord.objects.filter(project=project, status=AppRecord.Status.ACTIVE)
        for row in rows.order_by("pk"):
            records[row.key] = ProjectRecord(kind=row.kind, text=row.text, reason=row.reason)
        context = cls(
            project_id=project.pk,
            prompt_id=prompt_id,
            user_profile=project.user_profile,
            name=project.name,
            description=project.description,
            files=files,
            guidance=Guidance.from_files(generated),
            secrets={name: name in saved for name in names},
            records=records,
            extensions=extensions_text(project.user_profile.account),
            folder=ConnectedFolder.of_project(project.pk),
            explains_git=explains_git(project),
            team=run_text(latest_run(prompt_id)),
        )
        return context

    @property
    def design(self) -> str:
        """The text of the design document, or an empty string if it does not exist."""
        file = self.files.get(DESIGN_PATH)
        return file.content if file is not None else ""

    @property
    def manifests(self) -> dict[str, ProjectFile]:
        """The project's manifests, keyed by path, excluding those that have been deleted."""
        return {path: file for path, file in self.files.items() if file.kind and not file.is_deleted}

    def decide(self, tool: FileTool, path: str) -> Decision:
        """
        Evaluate the project's permission rules for an operation on a file.

        :param tool: The operation: ``Read`` or ``Edit``.
        :param path: The file's path.
        :returns: The decision. Until the project's repository has been generated, and with it the permission rules,
            only the design document is accessible.
        """
        if not self.guidance.is_ready:
            return "allow" if path == DESIGN_PATH else "deny"
        return self.guidance.permissions.decide(tool, path)

    def refusal(self, tool: FileTool, path: str) -> str:
        """
        Return the reason that an operation on a file is not permitted.

        :param tool: The operation: ``Read`` or ``Edit``.
        :param path: The file's path.
        :returns: An error message for the LLM, or an empty string if the operation is permitted. A decision of ``ask``
            counts as permitted, because the user's approval is obtained before the tool runs.
        """
        if not self.guidance.is_ready and path != DESIGN_PATH:
            return NOT_READY
        if self.decide(tool, path) == "deny":
            return f"path: the project's permissions deny {tool} for {path}. Tell the person, and let them decide."
        return ""

    def write(self, path: str, content: str, kind: str = "", name: str = "") -> ProjectFile:
        """
        Write a file to the in-memory copy of the project.

        :param path: The file's path.
        :param content: The complete new text.
        :param kind: The manifest's kind, or an empty string if the file is not a manifest.
        :param name: The manifest's name, or an empty string if the file is not a manifest.
        :returns: The new file, which retains the digest of the version that was last applied.
        """
        earlier = self.files.get(path)
        applied_digest = earlier.applied_digest if earlier is not None else ""
        file = ProjectFile(
            content=content, written_at=self.next_write(), kind=kind, name=name, applied_digest=applied_digest
        )
        self.files[path] = file
        return file

    def next_write(self) -> datetime.datetime:
        """
        Return a timestamp for a write that is strictly later than that of the previous one.

        The tasks that save files may run out of order, and rely on these timestamps to discard outdated writes.

        :returns: The current time, or one microsecond after the previous write if the clock has not advanced since.
        """
        earliest = self.last_write + datetime.timedelta(microseconds=1)
        self.last_write = max(timezone.now(), earliest)
        return self.last_write

    def records_text(self, kind: str) -> str:
        """
        Format the active records of a kind for the system prompt.

        :param kind: A value of :class:`AppRecord.Kind`.
        :returns: One line for each record, including its key and reason, or a placeholder if there are none.
        """
        lines = []
        for key, record in self.records.items():
            if record.kind != kind:
                continue
            line = f"- [{key}] {record.text}"
            if record.reason:
                line = f"{line} Reason: {record.reason}"
            lines.append(line)
        if not lines:
            return "(None yet.)"
        return "\n".join(lines)

    def manifests_text(self) -> str:
        """
        Format the list of manifests for the system prompt.

        The list omits the text of the manifests, which the LLM reads with a tool.

        :returns: One line for each manifest, including its state and any error from the last apply, or a placeholder if
            there are none.
        """
        lines = []
        for path, file in self.files.items():
            if not file.kind or file.state is None:
                continue
            line = f"- {path}: {file.kind} {file.name}, {file.state}"
            if file.apply_error:
                line = f"{line}. The last apply failed: {file.apply_error}"
            lines.append(line)
        if not lines:
            return "(None yet.)"
        return "\n".join(lines)

    def secrets_text(self) -> str:
        """
        Format the list of requested Secrets for the system prompt.

        :returns: One line for each Secret, stating whether the user has saved it, or a placeholder if there are none.
        """
        lines = []
        for name, is_saved in self.secrets.items():
            state = "saved" if is_saved else "the person hasn't entered it yet"
            lines.append(f"- {name}: {state}")
        if not lines:
            return "(None yet.)"
        return "\n".join(lines)

    def design_text(self) -> str:
        """
        Format the design document for the system prompt.

        :returns: The document. If it is unchanged since the template generated it, a note to that effect precedes it.
        """
        file = self.files.get(DESIGN_PATH)
        if file is None or not file.content:
            return NO_DESIGN
        if file.is_as_generated:
            return f"{TEMPLATE_DESIGN}\n\n{file.content}"
        return file.content

    def instructions(self, is_member: bool = False) -> str:
        """
        Compose the project's section of the system prompt.

        :param is_member: Whether the prompt is that of a member of App Builder's team. Members do not converse with the
            user, so the parts about git, the connected folder and the team are omitted.
        :returns: The section, which begins with :data:`PROJECT_MARKER`.
        """
        requirements = self.records_text(AppRecord.Kind.REQUIREMENT)
        decisions = self.records_text(AppRecord.Kind.DECISION)
        notes = self.records_text(AppRecord.Kind.NOTE)
        conversation = [
            f"## Git and GitHub\n\n{EXPLAIN_GIT if self.explains_git else GIT_IS_KNOWN}",
            f"## The person's folder\n\n{self.folder.instructions() if self.folder else NO_FOLDER}",
            f"## Your team\n\n{self.team}",
        ]
        if is_member:
            conversation = []
        parts = [
            PROJECT_MARKER,
            f"Name: {self.name}",
            f"Description: {self.description or '(None yet.)'}",
            self.guidance.instructions(),
            index_text(),
            f"## Smarter Extensions on this platform\n\n{self.extensions}",
            *conversation,
            f"## Requirements\n\n{requirements}",
            f"## Decisions\n\n{decisions}",
            f"## Your own notes\n\n{notes}",
            f"## Manifests, compared with the platform\n\n{self.manifests_text()}",
            f"## Secrets that you asked for\n\n{self.secrets_text()}",
            f"## {DESIGN_PATH}, as it is now\n\n{self.design_text()}",
        ]
        return "\n\n".join(part for part in parts if part)


__all__ = [
    "EXPLAIN_GIT",
    "GIT_IS_KNOWN",
    "NO_DESIGN",
    "PROJECT_MARKER",
    "TEMPLATE_DESIGN",
    "ProjectContext",
    "ProjectFile",
    "ProjectRecord",
]
