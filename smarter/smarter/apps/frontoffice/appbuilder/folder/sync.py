"""
Keep a connected folder and a project's own files the same.

The folder is the source of truth, and the table is its copy. :attr:`AppFile.synced_digest` is what both had when they last
agreed, so it says which side changed since. A file that changed on one side only is copied to the other. One that changed
on both is left alone on both, and App Builder asks the person about it.
"""

from dataclasses import dataclass, field
from typing import Literal, Optional

from django.db import transaction
from django.utils import timezone

from smarter.apps.frontoffice.appbuilder.const import (
    ARCHITECTURE_PATH,
    PERMISSIONS_PATH,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.signals import (
    app_folder_conflicted,
    app_folder_synced,
)

from .channel import FolderConnection, save_connection
from .contract import FileToDelete, FileToWrite, SyncRequest, SyncResponse

NO_FILE = ""
"""The digest of a file that a side doesn't have."""

Difference = Literal["none", "to_folder", "to_project", "conflict"]
"""Where a file is to be copied, if the two sides differ."""


def is_safe_path(path: str) -> bool:
    """
    Return whether a path stays inside of the folder, and isn't git's own or a private file.

    The cli checks it again, on the person's computer. git ignores the private files, so that the cli never names one.

    :param path: A path that the cli sent.
    :returns: True if the project may keep the file.
    """
    if not path or path.startswith("/") or "\\" in path or "\0" in path:
        return False
    parts = path.split("/")
    if any(part in ("", ".", "..", ".git", ".smarter") for part in parts):
        return False
    return parts[-1] != ".env" and not path.endswith(".private.yaml")


@dataclass(frozen=True)
class ProjectSide:
    """What the project knows of a file."""

    digest: str = NO_FILE
    """The digest of its own copy, or empty if it has none."""

    synced_digest: str = NO_FILE
    """What both sides had when they last agreed, or empty if they never did."""

    is_as_generated: bool = False
    """Whether its copy is the template's, which nobody has changed."""

    @classmethod
    def from_model(cls, file: AppFile) -> "ProjectSide":
        """
        Read what the project knows of a file from its row.

        :param file: The row.
        :returns: The project's side.
        """
        digest = NO_FILE if file.is_deleted else content_digest(file.content)
        return cls(digest=digest, synced_digest=file.synced_digest, is_as_generated=file.is_as_generated)


def difference_of(path: str, project: ProjectSide, folder_digest: str) -> Difference:
    """
    Return where a file is to be copied.

    :param path: The file's path.
    :param project: What the project knows of it.
    :param folder_digest: The digest of the folder's file, or empty if it has none.
    :returns: The direction, or ``conflict`` if both sides changed.
    """
    if project.digest == folder_digest:
        return "none"
    if path == PERMISSIONS_PATH and folder_digest != NO_FILE:
        # the person's own computer always decides what may happen on it.
        return "to_project"
    if path == ARCHITECTURE_PATH and project.digest != NO_FILE:
        # Smarter draws it from the manifests, so its own is always the right one.
        return "to_folder"
    if folder_digest == project.synced_digest:
        return "to_folder"
    if project.digest == project.synced_digest:
        return "to_project"
    if project.is_as_generated and project.synced_digest == NO_FILE:
        # a folder that had a file of its own before it was connected, e.g. a README, keeps it.
        return "to_project"
    return "conflict"


@dataclass
class SyncPlan:
    """What to do so that both sides are the same."""

    to_folder: list[str] = field(default_factory=list)
    to_project: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    agreed: list[str] = field(default_factory=list)
    """The files that are the same on both sides, which the project didn't know yet."""


def plan_sync(project: dict[str, ProjectSide], folder: dict[str, str]) -> SyncPlan:
    """
    Compare a project's files with a folder's.

    :param project: What the project knows of each file, by its path.
    :param folder: The digest of each of the folder's files, by its path.
    :returns: What to do.
    """
    plan = SyncPlan()
    for path in sorted({*project, *folder}):
        side = project.get(path, ProjectSide())
        folder_digest = folder.get(path, NO_FILE)
        difference = difference_of(path, side, folder_digest)
        if difference == "to_folder":
            plan.to_folder.append(path)
        elif difference == "to_project":
            plan.to_project.append(path)
        elif difference == "conflict":
            plan.conflicts.append(path)
        elif side.synced_digest != folder_digest:
            plan.agreed.append(path)
    return plan


def connect_folder(project: AppProject, folder_id: str, folder_name: str) -> bool:
    """
    Remember which folder a project is connected to.

    What the project and another folder last agreed on says nothing about this one, so it is forgotten. Otherwise, a new
    and empty folder would look as if the person had deleted every file.

    :param project: The project.
    :param folder_id: The folder's id.
    :param folder_name: The folder's name.
    :returns: True if the project wasn't last connected to this folder.
    """
    is_new = project.folder_id != folder_id
    if not is_new and project.folder_name == folder_name:
        return False
    with transaction.atomic():
        if is_new:
            AppFile.objects.filter(project=project).update(synced_digest=NO_FILE)
        AppProject.objects.filter(pk=project.pk).update(folder_id=folder_id, folder_name=folder_name)
    project.folder_id = folder_id
    project.folder_name = folder_name
    return is_new


def save_folder_changes(
    project: AppProject, request: SyncRequest, rows: dict[str, AppFile], plan: SyncPlan
) -> set[str]:
    """
    Queue the saving of what the folder sent, and of what both sides agree on.

    :param project: The project.
    :param request: What the folder has.
    :param rows: The project's files, by path.
    :param plan: What is to be done.
    :returns: The paths of the files that the project now has as the folder does.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.appbuilder.tasks.queue import (
        queue_save_app_folder_files,
    )

    wanted = set(plan.to_project)
    contents: dict[str, Optional[str]] = {}
    for file in request.contents:
        # a file that changed again since the cli read it is sent with a later request.
        if file.path in wanted and content_digest(file.content) == request.files.get(file.path):
            contents[file.path] = file.content
    for path in plan.to_project:
        if path not in request.files:
            contents[path] = None
    agreed = {}
    for path in plan.agreed:
        if path in rows:
            agreed[path] = request.files.get(path, NO_FILE)
    if contents or agreed:
        queue_save_app_folder_files(project.pk, project.folder_id, contents, agreed, timezone.now())
    return set(contents)


def sync_folder(project: AppProject, connection: FolderConnection, request: SyncRequest) -> SyncResponse:
    """
    Compare a folder with its project, save what the folder sent, and say what the cli does next.

    :param project: The project.
    :param connection: Its connection.
    :param request: What the folder has now.
    :returns: What to write, delete and send, and the files that changed on both sides.
    """
    rows = {file.path: file for file in AppFile.objects.filter(project=project)}
    folder = {path: digest for path, digest in request.files.items() if is_safe_path(path)}
    skipped = set(request.skipped)
    sides = {path: ProjectSide.from_model(file) for path, file in rows.items() if path not in skipped}
    plan = plan_sync(sides, folder)
    saved = save_folder_changes(project, request, rows, plan)
    write = []
    delete = []
    for path in plan.to_folder:
        file = rows[path]
        expected_digest = folder.get(path, NO_FILE)
        if file.is_deleted:
            delete.append(FileToDelete(path=path, expected_digest=expected_digest))
        else:
            write.append(FileToWrite(path=path, content=file.content, expected_digest=expected_digest))
    send = [path for path in plan.to_project if path not in saved]
    connection.is_synced = not write and not delete and not send
    connection.rules = request.rules
    connection.git = request.git
    new_conflicts = set(plan.conflicts) - set(connection.conflicts)
    connection.conflicts = plan.conflicts
    save_connection(project.pk, connection)
    # the cli compares the folder every few seconds, and mostly finds nothing to exchange.
    sent = len(write) + len(delete)
    if saved or sent:
        app_folder_synced.send(sender=sync_folder, project_id=project.pk, received=len(saved), sent=sent)
    if new_conflicts:
        app_folder_conflicted.send(sender=sync_folder, project_id=project.pk, count=len(new_conflicts))
    return SyncResponse(write=write, delete=delete, send=send, conflicts=plan.conflicts)


__all__ = [
    "NO_FILE",
    "ProjectSide",
    "connect_folder",
    "difference_of",
    "is_safe_path",
    "plan_sync",
    "sync_folder",
]
