"""
Functions that queue the storage app's Celery tasks.

Application code must queue the app's tasks through these functions, and never by calling ``<task>.delay()`` or
``<task>.apply_async()`` directly (ADR-030, rule 10). Each function queues its task when the current database
transaction commits, so that a worker never runs before the data that it depends on is visible.

Celery Beat schedules the periodic tasks ``measure_storage``, ``check_storage_lifecycles`` and ``backup_databases`` by
name, without these functions.
"""

from django.db import transaction

from .storage import (
    backup_database,
    delete_storage_data,
    email_database_backup,
    measure_storage,
    provision_database,
    record_storage_use,
    remove_database,
    remove_files,
    run_database_scripts,
)


def queue_provision_database(database_id: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.provision_database` task.

    The task creates the database of a Database.

    :param database_id: The primary key of the Database.
    """
    transaction.on_commit(lambda: provision_database.delay(database_id))


def queue_remove_database(database_name: str) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.remove_database` task.

    The task deletes the database of a Database that has been deleted.

    :param database_name: The name of the database on the server.
    """
    transaction.on_commit(lambda: remove_database.delay(database_name))


def queue_remove_files(folder: str) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.remove_files` task.

    The task removes the files of a FileStore that has been deleted.

    :param folder: The folder of the FileStore in the private bucket.
    """
    transaction.on_commit(lambda: remove_files.delay(folder))


def queue_run_database_scripts(database_id: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.run_database_scripts` task.

    The task runs the approved SQL scripts of a Database.

    :param database_id: The primary key of the Database.
    """
    transaction.on_commit(lambda: run_database_scripts.delay(database_id))


def queue_record_storage_use(kind: str, pk: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.record_storage_use` task.

    The task records that a resource is in use, which restarts its inactivity period.

    :param kind: The SAM kind of the resource, ``Database`` or ``FileStore``.
    :param pk: The primary key of the resource.
    """
    transaction.on_commit(lambda: record_storage_use.delay(kind, pk))


def queue_backup_database(database_id: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.backup_database` task.

    The task backs up a single Database.

    :param database_id: The primary key of the Database.
    """
    transaction.on_commit(lambda: backup_database.delay(database_id))


def queue_email_database_backup(database_id: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.email_database_backup` task.

    The task emails the owner of a Database a download link for a backup.

    :param database_id: The primary key of the Database.
    """
    transaction.on_commit(lambda: email_database_backup.delay(database_id))


def queue_delete_storage_data(kind: str, pk: int) -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.delete_storage_data` task.

    The task deletes the data of a resource whose lifecycle has ended.

    :param kind: The SAM kind of the resource, ``Database`` or ``FileStore``.
    :param pk: The primary key of the resource.
    """
    transaction.on_commit(lambda: delete_storage_data.delay(kind, pk))


def queue_measure_storage() -> None:
    """
    Queue the :func:`~smarter.apps.backoffice.storage.tasks.storage.measure_storage` task.

    The task measures every Database and FileStore, and enforces their size limits.
    """
    transaction.on_commit(lambda: measure_storage.delay())


__all__ = [
    "queue_backup_database",
    "queue_delete_storage_data",
    "queue_email_database_backup",
    "queue_measure_storage",
    "queue_provision_database",
    "queue_record_storage_use",
    "queue_remove_database",
    "queue_remove_files",
    "queue_run_database_scripts",
]
