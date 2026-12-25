"""
The project that a prompt works on, as App Builder's LLM reads it.

Each prompt starts with the project's guidance, its design document, its active requirements, decisions and notes,
and the state of its manifests and Secrets, at the end of the system prompt, so the LLM knows them however long the conversation is, and even after its older messages were summed up
(ADR-051). The prompt's own tool calls change this copy at once, and a worker saves each change, so a tool that reads
what an earlier one wrote finds it.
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
"""The heading of the project's part of the system prompt, which each prompt replaces."""

NO_DESIGN = "(Nothing is written yet.)"
"""What the LLM reads in place of an empty design document."""


TEMPLATE_DESIGN = "(This is still the template's. Nothing is written about the app yet.)"
"""What the LLM reads before the design document that the template generated."""


EXPLAIN_GIT = (
    "The person hasn't made an app before, or not for a long time, so assume that git and GitHub are new to them. Once "
    "you both know what the app is for, tell them, in a few plain sentences, that the app is a folder of files kept in a "
    "git repository, what git and GitHub each do for them, and that setting up a repository is part of making an app. "
    "Point them to the guide, which the git icon at the left edge of the page opens, ask whether they have a GitHub "
    "account, and help them one step at a time. Explain it once: if you already did in this conversation, don't repeat it."
)
"""What the LLM is told about git when the person may not know it."""

GIT_IS_KNOWN = "The person has made another app lately, so don't explain git or GitHub unless they ask."
"""What the LLM is told about git when the person knows it."""


@dataclass
class ProjectRecord:
    """An active requirement, decision or note of the project."""

    kind: str
    text: str
    reason: str


@dataclass
class ProjectFile:
    """A file of the project, as the prompt reads and changes it."""

    content: str
    written_at: datetime.datetime
    kind: str = ""
    """A manifest's kind, or empty for any other file."""

    name: str = ""
    """A manifest's name, or empty for any other file."""

    is_deleted: bool = False
    is_as_generated: bool = False
    """Whether the template generated it, and nothing has changed it since."""

    applied_digest: str = ""
    apply_error: str = ""

    @classmethod
    def from_model(cls, file: AppFile) -> "ProjectFile":
        """
        Read a file from its row.

        :param file: The row.
        :returns: The file.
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
        """How a manifest compares with what was applied."""
        return manifest_state(self.content, self.applied_digest, self.is_deleted)


@dataclass
class ProjectContext:
    """A project, as one prompt reads and changes it."""

    project_id: int
    prompt_id: int
    user_profile: UserProfile
    """The person, in the account of the project."""

    name: str
    description: str
    files: dict[str, ProjectFile] = field(default_factory=dict)
    """The project's files, by path, with the manifests that were deleted."""

    guidance: Guidance = field(default_factory=Guidance)
    secrets: dict[str, bool] = field(default_factory=dict)
    """Whether the person has saved each Secret that App Builder asked for, by its name."""

    records: dict[str, ProjectRecord] = field(default_factory=dict)
    """The active requirements, decisions and notes, by key, oldest first."""

    extensions: str = NO_EXTENSIONS
    """The Extensions that the person's account may use, a line each."""

    folder: Optional[ConnectedFolder] = None
    """The person's connected folder, or None."""

    explains_git: bool = False
    """Whether to explain git and GitHub to the person."""

    team: str = ""
    """The state of the team's last run."""

    last_write: datetime.datetime = field(default_factory=timezone.now)
    """When the prompt last wrote a file."""

    @classmethod
    def from_project(cls, project: AppProject, prompt_id: int) -> "ProjectContext":
        """
        Read a project from the database.

        :param project: The project.
        :param prompt_id: The id of its chat session.
        :returns: The project as the prompt starts with it.
        """
        files = {}
        for file in AppFile.objects.filter(project=project).order_by("path"):
            files[file.path] = ProjectFile.from_model(file)
        generated = {path: file.content for path, file in files.items() if file.is_as_generated}
        permissions = files.get(PERMISSIONS_PATH)
        if permissions is not None:
            # the rules are the person's own, so a change to them on their computer counts.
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
        """The design document, or empty until there is one."""
        file = self.files.get(DESIGN_PATH)
        return file.content if file is not None else ""

    @property
    def manifests(self) -> dict[str, ProjectFile]:
        """The manifests that the project has, by path."""
        return {path: file for path, file in self.files.items() if file.kind and not file.is_deleted}

    def decide(self, tool: FileTool, path: str) -> Decision:
        """
        Return what the project's permissions say of a file.

        :param tool: ``Read`` or ``Edit``.
        :param path: The file's path.
        :returns: The decision. Until the project has its permissions, App Builder may write the design alone.
        """
        if not self.guidance.is_ready:
            return "allow" if path == DESIGN_PATH else "deny"
        return self.guidance.permissions.decide(tool, path)

    def refusal(self, tool: FileTool, path: str) -> str:
        """
        Return why a tool may not touch a file.

        :param tool: ``Read`` or ``Edit``.
        :param path: The file's path.
        :returns: What the LLM is told, or empty if it may. A file to ask about isn't refused: the tool waited for the
            person before it ran.
        """
        if not self.guidance.is_ready and path != DESIGN_PATH:
            return NOT_READY
        if self.decide(tool, path) == "deny":
            return f"path: the project's permissions deny {tool} for {path}. Tell the person, and let them decide."
        return ""

    def write(self, path: str, content: str, kind: str = "", name: str = "") -> ProjectFile:
        """
        Write a file in this prompt's copy of the project.

        :param path: The file's path.
        :param content: Its whole text.
        :param kind: A manifest's kind, or empty.
        :param name: A manifest's name, or empty.
        :returns: The file.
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
        Return the moment of a write, which is always later than the prompt's last one.

        :returns: Now, or a microsecond after the last write, if the clock hasn't moved since.
        """
        earliest = self.last_write + datetime.timedelta(microseconds=1)
        self.last_write = max(timezone.now(), earliest)
        return self.last_write

    def records_text(self, kind: str) -> str:
        """
        Return the active records of one kind, as the LLM reads them.

        :param kind: One of :class:`AppRecord.Kind`'s values.
        :returns: One line for each, with its key, or "(None yet.)".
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
        Return the manifests, as the LLM reads them: their text is read with a tool.

        :returns: One line for each, with its state and why it wasn't applied, or "(None yet.)".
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
        Return the Secrets that App Builder asked for, as the LLM reads them.

        :returns: One line for each, or "(None yet.)".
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
        Return the design document, as the LLM reads it.

        :returns: The document, with a note while it is still the template's.
        """
        file = self.files.get(DESIGN_PATH)
        if file is None or not file.content:
            return NO_DESIGN
        if file.is_as_generated:
            return f"{TEMPLATE_DESIGN}\n\n{file.content}"
        return file.content

    def instructions(self, is_member: bool = False) -> str:
        """
        Return the project's part of the system prompt.

        :param is_member: Whether it is for a member of the team, who doesn't talk to the person.
        :returns: The text, which starts with :data:`PROJECT_MARKER`.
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
