"""
Queueing: the functions through which all other code starts App Builder's Celery tasks.

Each task has a ``queue_*`` function in this module, and all other code calls that function instead of the task's own
``delay()`` or ``apply_async()`` (ADR-030, rule 10). The ``queue_*`` functions apply the same rules to every task:

- **The task starts after the current transaction commits.** A worker that started earlier might not find the rows that
  the transaction saves.
- **The arguments are plain values**, which Celery can send to the worker as JSON. For example, a ``datetime`` becomes a
  string in ISO 8601 format.
- **A task that saves App Builder's work runs immediately if the caller is itself a Celery task.** The members of App
  Builder's team run in Celery tasks, and the next step of a run may read what the previous step wrote. :func:`save`
  implements the rule.

The exception is ``purge_app_projects``, which has no function here, because Celery Beat schedules it by name.

The arguments contain the user's private data, and must never be logged.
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
    Queue a task that saves data, or run it synchronously if the caller is itself running in a Celery task.

    The members of App Builder's team run in Celery tasks, and the next step of a run may immediately read what the
    previous one wrote. In both cases, the task starts only after the current transaction commits.

    :param task: The Celery task.
    :param args: The task's arguments.
    """
    # Celery's current_task evaluates to False outside of a task.
    if current_task:
        transaction.on_commit(lambda: task(*args))
        return
    transaction.on_commit(lambda: task.delay(*args))


def queue_build_app_deboard_pack(project_id: int, pack_id: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.deboard.build_app_deboard_pack`.

    :param project_id: The project's id.
    :param pack_id: The archive's id.
    """
    transaction.on_commit(lambda: build_app_deboard_pack.delay(project_id, pack_id))


def queue_generate_app_repository(project_id: int) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.repositories.generate_app_repository`.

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
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_file`.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param content: The complete text of the file.
    :param written_at: The time at which App Builder wrote it.
    :param kind: The manifest's kind, or empty for any other file.
    :param name: The manifest's name, or empty for any other file.
    :param is_in_folder: Whether the connected folder already contains this version.
    """
    written = written_at.isoformat()
    save(save_app_file, project_id, path, content, written, kind, name, is_in_folder)


def queue_delete_app_file(
    project_id: int, path: str, written_at: datetime.datetime, is_in_folder: bool = False
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.delete_app_file`.

    :param project_id: The project's id.
    :param path: The file's path in the app's repository.
    :param written_at: The time at which App Builder deleted it.
    :param is_in_folder: Whether the file has already been deleted from the connected folder.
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
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_folder_files`.

    :param project_id: The project's id.
    :param folder_id: The folder's id.
    :param contents: The text of each file that changed in the folder, by path, or None for a file that was deleted.
    :param agreed: The digest of each file that is already identical on both sides, by path, or empty for a file that
        neither side has.
    :param written_at: The time at which the platform received the changes.
    """
    written = written_at.isoformat()
    transaction.on_commit(lambda: save_app_folder_files.delay(project_id, folder_id, contents, agreed, written))


def queue_save_app_apply(
    project_id: int, path: str, content: str, written_at: datetime.datetime, kind: str, name: str, error: str = ""
) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_apply`.

    :param project_id: The project's id.
    :param path: The manifest's path in the app's repository.
    :param content: The text of the manifest that was applied.
    :param written_at: The time at which App Builder wrote the manifest.
    :param kind: The manifest's kind.
    :param name: The manifest's name.
    :param error: The error message if the manifest could not be applied, or empty if it was applied.
    """
    written = written_at.isoformat()
    transaction.on_commit(lambda: save_app_apply.delay(project_id, path, content, written, kind, name, error))


def queue_save_app_secret(project_id: int, name: str, description: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_secret`.

    :param project_id: The project's id.
    :param name: The Secret's name.
    :param description: The Secret's purpose.
    """
    save(save_app_secret, project_id, name, description)


def queue_save_app_record(project_id: int, key: str, kind: str, text: str, reason: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.save_app_record`.

    :param project_id: The project's id.
    :param key: The record's key, which is unique within the project.
    :param kind: One of the values of :class:`~smarter.apps.frontoffice.appbuilder.models.AppRecord.Kind`.
    :param text: The text of the record.
    :param reason: The rationale, or empty.
    """
    save(save_app_record, project_id, key, kind, text, reason)


def queue_withdraw_app_record(project_id: int, key: str, reason: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.withdraw_app_record`.

    :param project_id: The project's id.
    :param key: The record's key, which is unique within the project.
    :param reason: The reason that the record no longer applies.
    """
    save(withdraw_app_record, project_id, key, reason)


def queue_describe_app_project(project_id: int, name: str, description: str) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.describe_app_project`.

    :param project_id: The project's id.
    :param name: The app's name.
    :param description: The app's purpose, in one or two sentences.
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
