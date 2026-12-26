"""
Synchronization: how Smarter determines which copy of a file is the current one.

While a folder is connected, each file of an app exists twice: in the user's folder, and in the project, as a row of the
:class:`~smarter.apps.frontoffice.appbuilder.models.AppFile` table. The user edits the folder's copy, and App Builder
may change the project's copy. ``sync.py`` compares the two, and copies each change to the other side without
overwriting anyone's work.

**How it works**

The CLI regularly sends the digest of each file in the folder. A digest is a short code that is computed from the text
of the file, and that changes when the text changes. :func:`sync_folder` processes each request:

1. :func:`plan_sync` compares each file with the project's copy. :func:`difference_of` determines the direction in which
   to copy it.
2. :func:`save_folder_changes` queues the Celery task that saves the files that changed in the folder.
3. The response lists the files that the CLI must write, delete, and send in its next request.

**How Smarter determines which side has changed**

``AppFile.synced_digest`` is the digest that both copies had when they were last identical. A copy with a different
digest has changed since. In the following example, both copies had the digest ``a``:

.. code-block:: python

   # The user edited the file in the folder.
   difference_of(path, ProjectSide(digest="a", synced_digest="a"), "b")  # "to_project"

   # App Builder changed the file in the project.
   difference_of(path, ProjectSide(digest="b", synced_digest="a"), "a")  # "to_folder"

   # Both copies changed.
   difference_of(path, ProjectSide(digest="b", synced_digest="a"), "c")  # "conflict"

If there is a conflict, Smarter changes neither copy, and App Builder asks the user which version to keep.

**Exceptions**

- **The permission rules**: the folder's copy takes precedence, because the user decides what may run on their computer.
- **The architecture diagram**: the project's copy takes precedence, because Smarter generates the diagram.
- **Files that the folder contained before it was connected**: the user's own ``README.md``, for example, takes
  precedence over the one that Smarter generated from the template.

**Security**

:func:`is_safe_path` rejects every path outside the folder, the internal files of git and of the CLI, and private files
such as ``.env``. The CLI performs its own checks on the user's computer.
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
    app_folder_changed,
    app_folder_conflicted,
    app_folder_synced,
)

from .channel import FolderConnection, save_connection
from .contract import FileToDelete, FileToWrite, SyncRequest, SyncResponse

NO_FILE = ""
"""The digest that represents a missing file."""

Difference = Literal["none", "to_folder", "to_project", "conflict"]
"""The direction in which a file must be copied, ``none`` if both sides are identical, or ``conflict``."""


def is_safe_path(path: str) -> bool:
    """
    Return whether a path is inside the folder, and is neither git's or the CLI's own nor a private file.

    This is a second line of defense. The CLI performs its own checks on the user's computer, and does not report
    private files, because git ignores them.

    :param path: A path that the CLI sent.
    :returns: True if the project may store the file.
    """
    if not path or path.startswith("/") or "\\" in path or "\0" in path:
        return False
    parts = path.split("/")
    if any(part in ("", ".", "..", ".git", ".smarter") for part in parts):
        return False
    return parts[-1] != ".env" and not path.endswith(".private.yaml")


@dataclass(frozen=True)
class ProjectSide:
    """
    The project's copy of one file, for comparison with the folder's copy.

    :meth:`from_model` creates a :class:`ProjectSide` from a row of the database. A :class:`ProjectSide` with its
    default values represents a file that exists only in the folder.
    """

    digest: str = NO_FILE
    """The digest of the project's copy, or empty if it has none."""

    synced_digest: str = NO_FILE
    """The digest that both sides had when they were last in sync, or empty if they never were."""

    is_as_generated: bool = False
    """Whether the project's copy is still exactly as the template generated it."""

    @classmethod
    def from_model(cls, file: AppFile) -> "ProjectSide":
        """
        Create an instance from a database row.

        :param file: The row.
        :returns: The project's state of the file.
        """
        digest = NO_FILE if file.is_deleted else content_digest(file.content)
        return cls(digest=digest, synced_digest=file.synced_digest, is_as_generated=file.is_as_generated)


def difference_of(path: str, project: ProjectSide, folder_digest: str) -> Difference:
    """
    Determine the direction in which a file must be copied.

    :param path: The file's path.
    :param project: The project's state of the file.
    :param folder_digest: The digest of the folder's copy, or empty if it has none.
    :returns: The direction, ``none`` if both sides are identical, or ``conflict`` if both changed.
    """
    if project.digest == folder_digest:
        return "none"
    if path == PERMISSIONS_PATH and folder_digest != NO_FILE:
        # the user's own computer is always authoritative for what may run on it.
        return "to_project"
    if path == ARCHITECTURE_PATH and project.digest != NO_FILE:
        # Smarter generates the diagram from the manifests, so the project's copy is always authoritative.
        return "to_folder"
    if folder_digest == project.synced_digest:
        return "to_folder"
    if project.digest == project.synced_digest:
        return "to_project"
    if project.is_as_generated and project.synced_digest == NO_FILE:
        # preserve a file, e.g. a README, that the folder already contained before it was connected.
        return "to_project"
    return "conflict"


@dataclass
class SyncPlan:
    """
    The actions that synchronize a folder with its project, as lists of file paths.

    :func:`plan_sync` creates the plan, and :func:`sync_folder` carries it out. A file that needs no action is in none
    of the lists.
    """

    to_folder: list[str] = field(default_factory=list)
    to_project: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    agreed: list[str] = field(default_factory=list)
    """The files that are identical on both sides, but whose recorded ``synced_digest`` is out of date."""


def plan_sync(project: dict[str, ProjectSide], folder: dict[str, str]) -> SyncPlan:
    """
    Compare a project's files with those of a folder.

    :param project: The project's state of each file, by path.
    :param folder: The digest of each of the folder's files, by path.
    :returns: The actions that synchronize them.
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
    Record the folder that a project is connected to.

    If it is not the folder that was last connected, the recorded ``synced_digest`` of every file is cleared, because it
    does not apply to the new folder. Otherwise, an empty folder would appear to be one from which the user had deleted
    every file.

    :param project: The project.
    :param folder_id: The folder's id.
    :param folder_name: The folder's name.
    :returns: True if the folder is not the one that was last connected to the project.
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
    Queue a task that saves the files that the folder sent, and the digests of files that are already identical.

    :param project: The project.
    :param request: The current state of the folder.
    :param rows: The project's files, by path.
    :param plan: The actions that synchronize the two sides.
    :returns: The paths of the files that the task updates to match the folder, including deletions.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.appbuilder.tasks.queue import (
        queue_save_app_folder_files,
    )

    wanted = set(plan.to_project)
    contents: dict[str, Optional[str]] = {}
    for file in request.contents:
        # skip a file that changed after the CLI computed its digest: a later request sends it again.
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
    Compare a folder with its project, save the files that it sent, and return the changes that the CLI must make.

    This also updates the saved connection, and sends signals if the folder's state changed, files were exchanged, or
    new conflicts were found.

    :param project: The project.
    :param connection: The project's connection.
    :param request: The current state of the folder.
    :returns: The files to write, delete and send, and the files in conflict.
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
    before = (connection.is_synced, connection.git, connection.conflicts)
    connection.is_synced = not write and not delete and not send
    connection.rules = request.rules
    connection.git = request.git
    new_conflicts = set(plan.conflicts) - set(connection.conflicts)
    connection.conflicts = plan.conflicts
    save_connection(project.pk, connection)
    if before != (connection.is_synced, connection.git, connection.conflicts):
        app_folder_changed.send(sender=sync_folder, project_id=project.pk)
    # the CLI synchronizes every few seconds, usually without any changes, so send the signal only if there were some.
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
