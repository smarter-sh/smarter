"""
Celery tasks that save what App Builder writes in a project, and that delete idle projects.

The assistant's tools queue the writes (:mod:`smarter.apps.frontoffice.appbuilder.assistant.toolkit`), so that no prompt
waits for the database. Each returns False for a project that was deleted in the meantime. What they save is private to the
person, so only ids are logged.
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


def lock_project(project_id: int) -> Optional[AppProject]:
    """
    Return a project, locked until the transaction ends, so that two workers don't write in it at once.

    :param project_id: The project's id.
    :returns: The project, or None if it was deleted.
    """
    project = AppProject.objects.select_for_update().filter(pk=project_id).first()
    if project is None:
        logger.warning("project %s was deleted: nothing was saved", project_id)
    return project


def moment(text: str) -> datetime.datetime:
    """
    Return the moment that a task was given, in ISO 8601.

    :param text: The date and time.
    :returns: The moment.
    :raises SmarterValueError: If the text isn't a date and time.
    """
    parsed = parse_datetime(text)
    if parsed is None:
        raise SmarterValueError(f"not a date and time: {text}")
    return parsed


def write_file(project_id: int, path: str, written_at: str, **fields: Union[str, bool]) -> bool:
    """
    Save a file of a project as it was at one moment, unless a later version of it was saved already.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: The moment, in ISO 8601.
    :param fields: The file's fields at that moment, e.g. ``content``.
    :returns: True if the file was saved.
    :raises SmarterValueError: If ``written_at`` isn't a date and time.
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
        for name, value in fields.items():
            setattr(file, name, value)
        # the error was the earlier version's.
        file.apply_error = ""
        file.written_at = written
        file.save()
        if MANIFEST_PATH.fullmatch(path) is not None:
            app_manifests_changed.send(sender=write_file, project_id=project.pk, project=project)
        # saves its updated_at, by which the projects are listed.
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
    Save a file of a project, unless a later version of it was saved already.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param content: The file's whole text.
    :param written_at: When App Builder wrote it, in ISO 8601.
    :param kind: A manifest's kind, or empty.
    :param name: A manifest's name, or empty.
    :param is_in_folder: Whether the connected folder has this version already.
    :returns: True if the file was saved.
    :raises SmarterValueError: If ``written_at`` isn't a date and time.
    """
    fields: dict[str, Union[str, bool]] = {"content": content, "kind": kind, "name": name, "is_deleted": False}
    if is_in_folder:
        fields["synced_digest"] = content_digest(content)
    return write_file(project_id, path, written_at, **fields)


@app.task(name=f"{TASK_NAME_PREFIX}.delete_app_file", queue=QUEUE)
def delete_app_file(project_id: int, path: str, written_at: str, is_in_folder: bool = False) -> bool:
    """
    Mark a file of a project as deleted, unless it was written again since.

    Its row stays, so that an earlier write that arrives later doesn't bring the file back, and so that the project knows
    which resource the manifest left on the platform.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: When App Builder deleted it, in ISO 8601.
    :param is_in_folder: Whether it was deleted from the connected folder already.
    :returns: True if it was marked.
    :raises SmarterValueError: If ``written_at`` isn't a date and time.
    """
    fields: dict[str, Union[str, bool]] = {"content": "", "is_deleted": True}
    if is_in_folder:
        fields["synced_digest"] = ""
    return write_file(project_id, path, written_at, **fields)


def set_identity(file: AppFile) -> None:
    """
    Set a file's kind and name from its text, if it is a manifest.

    A person may be in the middle of changing a manifest in their editor. One that can't be read keeps the kind and name
    that it had, and the platform says what is wrong with it when it is applied.

    :param file: The file, whose content changed.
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
    Save what a connected folder changed, and what it and the project agree on.

    :param project_id: The project's id.
    :param folder_id: The folder's id. If another one was connected meanwhile, nothing is saved.
    :param contents: The text of each file that the folder changed, by its path, or None for one that it deleted.
    :param agreed: The digest of each other file that both sides have, by its path, or empty for one that neither has.
    :param written_at: When the folder sent it, in ISO 8601.
    :returns: True if it was saved.
    :raises SmarterValueError: If ``written_at`` isn't a date and time.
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
                # App Builder wrote it since: the next comparison says what to do.
                continue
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
            # saves its updated_at, by which the projects are listed.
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
    Save what became of applying a manifest.

    A worker may run this before :func:`save_app_file` has saved the manifest of the same prompt, so it is given the
    manifest too, and creates its row.

    :param project_id: The project's id.
    :param path: The manifest's path in the app's repository.
    :param content: The manifest, as it was applied.
    :param written_at: When App Builder wrote it, in ISO 8601.
    :param kind: Its kind.
    :param name: Its name.
    :param error: Why it wasn't applied, or empty if it was.
    :returns: True if it was saved.
    :raises SmarterValueError: If ``written_at`` isn't a date and time.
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
        _, is_new = AppFile.objects.update_or_create(
            project=project, path=path, defaults=changes, create_defaults={**changes, **manifest}
        )
        if is_new:
            app_manifests_changed.send(sender=save_app_apply, project_id=project.pk, project=project)
        project.save()
    return True


@app.task(name=f"{TASK_NAME_PREFIX}.save_app_secret", queue=QUEUE)
def save_app_secret(project_id: int, name: str, description: str) -> bool:
    """
    Save that a project's app needs a Secret, whose value the person enters in the page.

    :param project_id: The project's id.
    :param name: The Secret's name.
    :param description: What it is for.
    :returns: True if it was saved.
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

    :param project_id: The project's id.
    :param key: The record's key in its project.
    :param kind: One of :class:`AppRecord.Kind`'s values.
    :param text: What is required, or was decided.
    :param reason: Why, or empty.
    :returns: True if it was saved, also when it already had been.
    """
    with transaction.atomic():
        project = lock_project(project_id)
        if project is None:
            return False
        # a record that was withdrawn before this task ran exists already: only its text is filled in.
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

    A worker may run this before :func:`save_app_record` has saved a record of the same prompt. The record is then
    created, withdrawn, and the later task fills in its text.

    :param project_id: The project's id.
    :param key: The record's key in its project.
    :param reason: Why it no longer holds.
    :returns: True if it was withdrawn.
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
    Name and describe a project, once App Builder has learned what the app is.

    :param project_id: The project's id.
    :param name: The app's name.
    :param description: What it does, in a sentence or two.
    :returns: True if it was saved.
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
    Delete the projects that nobody has worked on for ``days``, with their conversations.

    Celery Beat runs it daily.

    A project is idle when neither it nor its conversation has changed since.

    :param days: The number of days to keep an idle project, or 0 to keep every project. Defaults to
        ``smarter_settings.app_appbuilder_project_max_age``.
    :returns: The number of projects deleted.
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
