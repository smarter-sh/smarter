"""
The one place that queues the storage app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or ``<task>.apply_async()``
anywhere else (ADR-030, rule 10). Each is queued once the current transaction commits. Celery Beat sends
``measure_storage``, ``check_storage_lifecycles`` and ``backup_databases`` by their names.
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
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.provision_database`, which creates a Database's database.

    :param database_id: The Database's id.
    """
    transaction.on_commit(lambda: provision_database.delay(database_id))


def queue_remove_database(database_name: str) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.remove_database`, which deletes the database of a deleted Database.

    :param database_name: The database's name on its server.
    """
    transaction.on_commit(lambda: remove_database.delay(database_name))


def queue_remove_files(folder: str) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.remove_files`, which removes the files of a deleted FileStore.

    :param folder: The FileStore's folder in the private bucket.
    """
    transaction.on_commit(lambda: remove_files.delay(folder))


def queue_run_database_scripts(database_id: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.run_database_scripts`, which runs a Database's approved scripts.

    :param database_id: The Database's id.
    """
    transaction.on_commit(lambda: run_database_scripts.delay(database_id))


def queue_record_storage_use(kind: str, pk: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.record_storage_use`, which records that storage is in use.

    :param kind: The resource's SAM kind.
    :param pk: The resource's id.
    """
    transaction.on_commit(lambda: record_storage_use.delay(kind, pk))


def queue_backup_database(database_id: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.backup_database`, which backs up a Database.

    :param database_id: The Database's id.
    """
    transaction.on_commit(lambda: backup_database.delay(database_id))


def queue_email_database_backup(database_id: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.email_database_backup`, which emails a Database's owner a link to a backup.

    :param database_id: The Database's id.
    """
    transaction.on_commit(lambda: email_database_backup.delay(database_id))


def queue_delete_storage_data(kind: str, pk: int) -> None:
    """
    Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.delete_storage_data`, which deletes data whose lifecycle has ended.

    :param kind: The resource's SAM kind.
    :param pk: The resource's id.
    """
    transaction.on_commit(lambda: delete_storage_data.delay(kind, pk))


def queue_measure_storage() -> None:
    """Queue :func:`~smarter.apps.backoffice.storage.tasks.storage.measure_storage`, which measures every Database and FileStore."""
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
