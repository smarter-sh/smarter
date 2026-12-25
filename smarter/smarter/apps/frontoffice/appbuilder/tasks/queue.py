"""
The one place that queues the App Builder app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or ``<task>.apply_async()``
anywhere else (ADR-030, rule 10). Each is queued once the current transaction commits. Celery Beat sends
``purge_app_projects`` by its name. What the tasks save is private to the person, and is never logged.
"""

import datetime
from typing import Optional

from celery import Task, current_task
from django.db import transaction

from .deboard import build_app_deboard_pack
from .projects import (
    delete_app_file,
    describe_app_project,
    save_app_apply,
    save_app_file,
    save_app_folder_files,
    save_app_record,
    save_app_secret,
    withdraw_app_record,
)
from .repositories import generate_app_repository


def save(task: Task, *args: object) -> None:
    """
    Have a worker save something, or save it at once in a worker.

    A member of App Builder's team runs in a worker, and the next step of its run may read what it wrote a moment later.

    :param task: The task that saves it.
    :param args: The task's arguments.
    """
    # Celery's current_task is false outside of a task.
    if current_task:
        transaction.on_commit(lambda: task(*args))
        return
    transaction.on_commit(lambda: task.delay(*args))


def queue_build_app_deboard_pack(project_id: int, pack_id: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.deboard.build_app_deboard_pack`, which makes a project's file.

    :param project_id: The project's id.
    :param pack_id: The file's id.
    """
    transaction.on_commit(lambda: build_app_deboard_pack.delay(project_id, pack_id))


def queue_generate_app_repository(project_id: int) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.repositories.generate_app_repository`, which generates a.

    project's repository.

    :param project_id: The project's id.
    """
    transaction.on_commit(lambda: generate_app_repository.delay(project_id))


def queue_save_app_file(
    project_id: int,
    path: str,
    content: str,
    written_at: datetime.datetime,
    kind: str = "",
    name: str = "",
    is_in_folder: bool = False,
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_file`, which saves a project's file.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param content: The file's whole text.
    :param written_at: When App Builder wrote it.
    :param kind: A manifest's kind, or empty.
    :param name: A manifest's name, or empty.
    :param is_in_folder: Whether the connected folder has this version already.
    """
    written = written_at.isoformat()
    save(save_app_file, project_id, path, content, written, kind, name, is_in_folder)


def queue_delete_app_file(
    project_id: int, path: str, written_at: datetime.datetime, is_in_folder: bool = False
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.delete_app_file`, which marks a file as deleted.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: When App Builder deleted it.
    :param is_in_folder: Whether it was deleted from the connected folder already.
    """
    written = written_at.isoformat()
    save(delete_app_file, project_id, path, written, is_in_folder)


def queue_save_app_folder_files(
    project_id: int,
    folder_id: str,
    contents: dict[str, Optional[str]],
    agreed: dict[str, str],
    written_at: datetime.datetime,
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_folder_files`, which saves a folder's files.

    :param project_id: The project's id.
    :param folder_id: The folder's id.
    :param contents: The text of each file that the folder changed, by its path, or None for one that it deleted.
    :param agreed: The digest of each other file that both sides have, by its path.
    :param written_at: When the folder sent it.
    """
    written = written_at.isoformat()
    transaction.on_commit(lambda: save_app_folder_files.delay(project_id, folder_id, contents, agreed, written))


def queue_save_app_apply(
    project_id: int, path: str, content: str, written_at: datetime.datetime, kind: str, name: str, error: str = ""
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_apply`, which saves an apply's result.

    :param project_id: The project's id.
    :param path: The manifest's path in the app's repository.
    :param content: The manifest, as it was applied.
    :param written_at: When App Builder wrote it.
    :param kind: Its kind.
    :param name: Its name.
    :param error: Why it wasn't applied, or empty if it was.
    """
    written = written_at.isoformat()
    transaction.on_commit(lambda: save_app_apply.delay(project_id, path, content, written, kind, name, error))


def queue_save_app_secret(project_id: int, name: str, description: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_secret`, which saves a Secret's name.

    :param project_id: The project's id.
    :param name: The Secret's name.
    :param description: What it is for.
    """
    save(save_app_secret, project_id, name, description)


def queue_save_app_record(project_id: int, key: str, kind: str, text: str, reason: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_record`, which saves a record.

    :param project_id: The project's id.
    :param key: The record's key in its project.
    :param kind: One of :class:`~smarter.apps.frontoffice.appbuilder.models.AppRecord.Kind`'s values.
    :param text: What is required, or was decided.
    :param reason: Why, or empty.
    """
    save(save_app_record, project_id, key, kind, text, reason)


def queue_withdraw_app_record(project_id: int, key: str, reason: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.withdraw_app_record`, which withdraws one.

    :param project_id: The project's id.
    :param key: The record's key in its project.
    :param reason: Why it no longer holds.
    """
    save(withdraw_app_record, project_id, key, reason)


def queue_describe_app_project(project_id: int, name: str, description: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.describe_app_project`, which names a project.

    :param project_id: The project's id.
    :param name: The app's name.
    :param description: What it does.
    """
    transaction.on_commit(lambda: describe_app_project.delay(project_id, name, description))


__all__ = [
    "queue_build_app_deboard_pack",
    "queue_delete_app_file",
    "queue_describe_app_project",
    "queue_generate_app_repository",
    "queue_save_app_apply",
    "queue_save_app_file",
    "queue_save_app_folder_files",
    "queue_save_app_record",
    "queue_save_app_secret",
    "queue_withdraw_app_record",
]
