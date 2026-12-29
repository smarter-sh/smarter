"""
Saving a project: the Celery tasks that write changes to the database.

App Builder may use many tools in a single answer. For example, it writes the design, records two decisions, and writes
three manifests. Each tool changes the project in memory, and queues a task that saves the change, so that the LLM can
continue without waiting for the database.

**What it provides**

- **Files**: :func:`save_app_file` and :func:`delete_app_file` save App Builder's changes. :func:`save_app_folder_files`
  saves the changes that the user made in a connected folder.
- **Applied manifests**: :func:`save_app_apply` saves the outcome of applying a manifest.
- **Requirements, decisions and notes**: :func:`save_app_record` and :func:`withdraw_app_record`.
- **Secrets**: :func:`save_app_secret` saves the name of a Secret that the app requires.
- **The app's name and description**: :func:`describe_app_project`.
- **The purge**: :func:`purge_app_projects` deletes the projects that have been idle for longer than the operator's
  retention period. Celery Beat runs it daily.

**Tasks that run out of order**

Celery may run two tasks in a different order from the one in which they were queued. For example, App Builder writes a
manifest, and then corrects it, and a worker saves the correction first. Three rules ensure that the correction is not
lost:

- **Each version of a file has a time**, at which it was written. :func:`write_file` discards a version that is not
  later than the saved one.
- **One task at a time changes a project.** :func:`lock_project` locks the project's row until the end of the
  transaction.
- **A task creates the row that it needs**, if the task that should have created the row has yet to run.

A task that saves a change returns False if the user has deleted the project in the meantime.

**Privacy**

The data is private to the user, so the tasks identify projects and files only by their ids in the log.
"""

import datetime
from typing import Optional, Union

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from smarter.apps.frontoffice.appbuilder.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.appbuilder.manifests import (
    MANIFEST_PATH,
    ManifestRefusedError,
    identity_of,
    parse,
)
from smarter.apps.frontoffice.appbuilder.models import (
    AppFile,
    AppProject,
    AppRecord,
    AppSecret,
)
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.projects import delete_project
from smarter.apps.frontoffice.appbuilder.signals import (
    app_apply_recorded,
    app_file_deleted,
    app_file_saved,
    app_manifests_changed,
    app_record_saved,
    app_record_withdrawn,
    app_renamed,
    app_secret_requested,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

QUEUE = smarter_settings.app_llmclient_tasks_celery_task_queue
"""The Celery queue of the tasks."""


def lock_project(project_id: int) -> Optional[AppProject]:
    """
    Return a project, and lock its row until the end of the transaction, to serialize concurrent writes to the project.

    :param project_id: The project's id.
    :returns: The project, or None if it has been deleted.
    """
    project = AppProject.objects.select_for_update().filter(pk=project_id).first()
    if project is None:
        logger.warning("project %s was deleted: nothing was saved", project_id)
    return project


def moment(text: str) -> datetime.datetime:
    """
    Parse a timestamp from a task's arguments.

    :param text: The timestamp, in ISO 8601 format.
    :returns: The timestamp.
    :raises SmarterValueError: If the text is not a valid timestamp.
    """
    parsed = parse_datetime(text)
    if parsed is None:
        raise SmarterValueError(f"not a date and time: {text}")
    return parsed


def write_file(project_id: int, path: str, written_at: str, **fields: Union[str, bool]) -> bool:
    """
    Save a version of a project file, unless the same or a later version has already been saved.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: The time at which this version was written, in ISO 8601 format.
    :param fields: The values of the model fields to set, e.g. ``content``.
    :returns: True if the file was saved.
    :raises SmarterValueError: If ``written_at`` is not a valid timestamp.
    """
    written = moment(written_at)
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        file = AppFile.objects.filter(project=project, path=path).first()
        if file is None:
            file = AppFile(project=project, path=path)
        elif file.written_at >= written:
            logger.debug("project %s: file %s has this version, or a later one", project_id, file.pk)
            return False
        file.keep_template_text()
        for name, value in fields.items():
            setattr(file, name, value)
        # clear the error, which applied to the previous version.
        file.apply_error = ""
        file.written_at = written
        file.save()
        if MANIFEST_PATH.fullmatch(path) is not None:
            app_manifests_changed.send(sender=write_file, project_id=project.pk, project=project)
        # update updated_at, which determines the order of the project list.
        project.save()
    signal = app_file_deleted if file.is_deleted else app_file_saved
    signal.send(sender=write_file, project_id=project_id, file_id=file.pk)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_file", queue=QUEUE)
def save_app_file(
    project_id: int,
    path: str,
    content: str,
    written_at: str,
    kind: str = "",
    name: str = "",
    is_in_folder: bool = False,
) -> bool:
    """
    Save a version of a project file, unless the same or a later version has already been saved.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param content: The complete text of the file.
    :param written_at: The time at which App Builder wrote it, in ISO 8601 format.
    :param kind: The manifest's kind, or empty for any other file.
    :param name: The manifest's name, or empty for any other file.
    :param is_in_folder: Whether the connected folder already contains this version.
    :returns: True if the file was saved.
    :raises SmarterValueError: If ``written_at`` is not a valid timestamp.
    """
    fields: dict[str, Union[str, bool]] = {"content": content, "kind": kind, "name": name, "is_deleted": False}
    if is_in_folder:
        fields["synced_digest"] = content_digest(content)
    return write_file(project_id, path, written_at, **fields)


@app.task(name=f"{TASK_NAME_PREFIX}.delete_app_file", queue=QUEUE)
def delete_app_file(project_id: int, path: str, written_at: str, is_in_folder: bool = False) -> bool:
    """
    Mark a project file as deleted, unless a later version has already been saved.

    The row is kept, so that a delayed write of an earlier version does not restore the file, and so that the project
    retains a reference to the resource that the manifest created on the platform.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: The time at which App Builder deleted it, in ISO 8601 format.
    :param is_in_folder: Whether the file has already been deleted from the connected folder.
    :returns: True if the file was marked as deleted.
    :raises SmarterValueError: If ``written_at`` is not a valid timestamp.
    """
    fields: dict[str, Union[str, bool]] = {"content": "", "is_deleted": True}
    if is_in_folder:
        fields["synced_digest"] = ""
    return write_file(project_id, path, written_at, **fields)


def set_identity(file: AppFile) -> None:
    """
    Update a file's kind and name from its text, if the file is a manifest.

    A manifest that cannot be parsed, e.g. because the user is still editing it, keeps its previous kind and name. The
    error is reported when the manifest is applied.

    :param file: The file, whose content has changed. It is modified, but not saved.
    """
    if MANIFEST_PATH.fullmatch(file.path) is None:
        return
    try:
        identity = identity_of(parse(file.content))
    except ManifestRefusedError:
        logger.debug("file %s: its manifest can't be read", file.pk)
        return
    file.kind = identity.kind
    file.name = identity.name


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_folder_files", queue=QUEUE)
def save_app_folder_files(
    project_id: int, folder_id: str, contents: dict[str, Optional[str]], agreed: dict[str, str], written_at: str
) -> bool:
    """
    Save the changes that were made in a connected folder.

    This also updates the recorded digests of files that are already identical on both sides.

    :param project_id: The project's id.
    :param folder_id: The folder's id. If a different folder has been connected in the meantime, nothing is saved.
    :param contents: The text of each file that changed in the folder, by path, or None for a file that was deleted.
    :param agreed: The digest of each file that is already identical on both sides, by path, or empty for a file that
        neither side has.
    :param written_at: The time at which the platform received the changes, in ISO 8601 format.
    :returns: True if the task completed, or False if the project was deleted or is connected to a different folder.
    :raises SmarterValueError: If ``written_at`` is not a valid timestamp.
    """
    written = moment(written_at)
    changed: list[AppFile] = []
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None or project.folder_id != folder_id:
            return False
        rows = {file.path: file for file in AppFile.objects.filter(project=project)}
        for path, content in contents.items():
            file = rows.get(path) or AppFile(project=project, path=path, written_at=written)
            if file.pk and file.written_at > written:
                # App Builder has written a later version: the next synchronization resolves the difference.
                continue
            file.keep_template_text()
            file.is_deleted = content is None
            file.content = content or ""
            file.synced_digest = "" if content is None else content_digest(content)
            file.written_at = written
            file.apply_error = ""
            set_identity(file)
            file.save()
            changed.append(file)
        for path, digest in agreed.items():
            row = rows.get(path)
            if row is None:
                continue
            own_digest = "" if row.is_deleted else content_digest(row.content)
            if own_digest == digest:
                AppFile.objects.filter(pk=row.pk).update(synced_digest=digest)
        if contents:
            app_manifests_changed.send(sender=save_app_folder_files, project_id=project.pk, project=project)
            # update updated_at, which determines the order of the project list.
            project.save()
    for file in changed:
        signal = app_file_deleted if file.is_deleted else app_file_saved
        signal.send(sender=save_app_folder_files, project_id=project_id, file_id=file.pk)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_apply", queue=QUEUE)
def save_app_apply(
    project_id: int, path: str, content: str, written_at: str, kind: str, name: str, error: str = ""
) -> bool:
    """
    Save the outcome of applying a manifest.

    This task may run before the :func:`save_app_file` task that the same prompt queued for the manifest. It therefore
    receives the manifest as well, and creates the file's row if it does not exist yet.

    :param project_id: The project's id.
    :param path: The manifest's path in the app's repository.
    :param content: The text of the manifest that was applied.
    :param written_at: The time at which App Builder wrote the manifest, in ISO 8601 format.
    :param kind: The manifest's kind.
    :param name: The manifest's name.
    :param error: The error message if the manifest could not be applied, or empty if it was applied.
    :returns: True if the outcome was saved.
    :raises SmarterValueError: If ``written_at`` is not a valid timestamp.
    """
    changes: SmarterDictType = {"apply_error": error}
    if not error:
        changes["applied_digest"] = content_digest(content)
        changes["applied_at"] = timezone.now()
    written = moment(written_at)
    manifest = {"content": content, "written_at": written, "kind": kind, "name": name}
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        file, is_new = AppFile.objects.update_or_create(
            project=project, path=path, defaults=changes, create_defaults={**changes, **manifest}
        )
        if is_new:
            app_manifests_changed.send(sender=save_app_apply, project_id=project.pk, project=project)
        project.save()
    app_apply_recorded.send(sender=save_app_apply, project_id=project_id, file_id=file.pk, is_applied=not error)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_secret", queue=QUEUE)
def save_app_secret(project_id: int, name: str, description: str) -> bool:
    """
    Record that a project's app requires a Secret, whose value the user enters on the project page.

    :param project_id: The project's id.
    :param name: The Secret's name.
    :param description: The Secret's purpose.
    :returns: True if the record was saved.
    """
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        AppSecret.objects.update_or_create(project=project, name=name, defaults={"description": description})
        project.save()
    app_secret_requested.send(sender=save_app_secret, project_id=project_id, name=name)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_record", queue=QUEUE)
def save_app_record(project_id: int, key: str, kind: str, text: str, reason: str) -> bool:
    """
    Save a requirement, a decision or a note of a project.

    The task is idempotent: running it again updates the existing record.

    :param project_id: The project's id.
    :param key: The record's key, which is unique within the project.
    :param kind: One of the values of :class:`AppRecord.Kind`.
    :param text: The text of the record.
    :param reason: The rationale, or empty.
    :returns: True if the record was saved.
    """
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        # if the record was withdrawn before this task ran, the row already exists, and keeps its status.
        AppRecord.objects.update_or_create(
            project=project, key=key, defaults={"kind": kind, "text": text, "reason": reason}
        )
        project.save()
    app_record_saved.send(sender=save_app_record, project_id=project_id, kind=kind)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.withdraw_app_record", queue=QUEUE)
def withdraw_app_record(project_id: int, key: str, reason: str) -> bool:
    """
    Mark a requirement, a decision or a note of a project as withdrawn.

    This task may run before the :func:`save_app_record` task that the same prompt queued for the record. In that case
    it creates the record as withdrawn, and the later task fills in the remaining fields.

    :param project_id: The project's id.
    :param key: The record's key, which is unique within the project.
    :param reason: The reason that the record no longer applies.
    :returns: True if the record was withdrawn.
    """
    changes = {"status": AppRecord.Status.WITHDRAWN, "withdrawn_reason": reason}
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        AppRecord.objects.update_or_create(
            project=project,
            key=key,
            defaults=changes,
            create_defaults={**changes, "kind": AppRecord.Kind.DECISION, "text": ""},
        )
        project.save()
    app_record_withdrawn.send(sender=withdraw_app_record, project_id=project_id)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.describe_app_project", queue=QUEUE)
def describe_app_project(project_id: int, name: str, description: str) -> bool:
    """
    Set a project's name and description, once App Builder has determined what the app does.

    :param project_id: The project's id.
    :param name: The app's name.
    :param description: The app's purpose, in one or two sentences.
    :returns: True if the project was saved.
    """
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        project.name = name
        project.description = description
        project.save()
    app_renamed.send(sender=describe_app_project, project_id=project_id)
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.purge_app_projects", queue=QUEUE)
def purge_app_projects(days: Optional[int] = None) -> int:
    """
    Delete projects that have been idle for more than ``days`` days, including their conversations.

    A project is idle if neither the project nor its conversation has changed during that period. Celery Beat runs this
    task daily.

    :param days: The retention period, in days, or 0 to keep all projects. Defaults to
        ``smarter_settings.app_appbuilder_project_max_age``.
    :returns: The number of projects that were deleted.
    """
    if days is None:
        days = smarter_settings.app_appbuilder_project_max_age
    if days == 0:
        logger.debug("every App Builder project is kept")
        return 0
    cutoff = timezone.now() - datetime.timedelta(days=days)
    projects = AppProject.objects.annotate(newest_message=Max("prompt__promptmessage__created_at"))
    is_quiet = Q(newest_message__isnull=True) | Q(newest_message__lt=cutoff)
    idle = projects.filter(is_quiet, updated_at__lt=cutoff)
    deleted = 0
    for project in idle:
        delete_project(project)
        deleted += 1
    logger.info("deleted %s App Builder projects that were idle for %s days", deleted, days)
    return deleted


__all__ = [
    "delete_app_file",
    "describe_app_project",
    "purge_app_projects",
    "save_app_apply",
    "save_app_file",
    "save_app_folder_files",
    "save_app_record",
    "save_app_secret",
    "withdraw_app_record",
]
