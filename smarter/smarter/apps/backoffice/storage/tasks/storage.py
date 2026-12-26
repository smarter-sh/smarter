"""
Celery tasks that provision, modify, back up, measure and delete the storage of users' apps (ADR-054).

The tasks run in the operational worker, which has write access to the platform's private bucket. They are queued by the
functions of :mod:`smarter.apps.backoffice.storage.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10), or
scheduled by Celery Beat.
"""

from smarter.apps.backoffice.storage import (
    databases,
    files,
    lifecycle,
    notices,
    scripts,
)
from smarter.apps.backoffice.storage.backups import back_up
from smarter.apps.backoffice.storage.const import TASK_NAME_PREFIX
from smarter.apps.backoffice.storage.exceptions import (
    AppStorageError,
    AppStorageRefusedError,
)
from smarter.apps.backoffice.storage.models import Database
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])

BACKUP_LINK_MINUTES = 60
"""The lifetime, in minutes, of the download link for a backup."""


@app.task(
    name=f"{TASK_NAME_PREFIX}.provision_database",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def provision_database(database_id: int) -> bool:
    """
    Create the database, logins, Secrets and SqlConnection of a Database.

    A failure is recorded in the Database's status, where its owner can see it.

    :param database_id: The primary key of the Database.
    :returns: True if the Database is ready, or False if it no longer exists, or cannot be created until its owner
        resolves a conflict.
    :raises AppStorageError: If the operation fails on the database server, in which case Celery retries the task.
    """
    try:
        database = databases.provision(database_id)
    except AppStorageRefusedError as e:
        databases.record_failure(database_id, e)
        return False
    except AppStorageError as e:
        databases.record_failure(database_id, e)
        raise
    return database is not None


@app.task(
    name=f"{TASK_NAME_PREFIX}.remove_database",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def remove_database(database_name: str) -> str:
    """
    Delete the database of a Database that has been deleted, after taking a final backup.

    :param database_name: The name of the database on the server.
    :returns: The object key of the final backup, or an empty string if the database was empty or did not exist.
    """
    return databases.remove(database_name)


@app.task(
    name=f"{TASK_NAME_PREFIX}.remove_files",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def remove_files(folder: str) -> str:
    """
    Remove the files of a FileStore that has been deleted.

    :param folder: The folder of the FileStore in the private bucket.
    :returns: The folder in which the files are retained for 30 days, or an empty string if there were none.
    """
    return files.remove(folder)


@app.task(name=f"{TASK_NAME_PREFIX}.run_database_scripts", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def run_database_scripts(database_id: int) -> int:
    """
    Run the approved SQL scripts of a Database, in order.

    The task is not retried, because a script that failed requires the attention of the Database's owner.

    :param database_id: The primary key of the Database.
    :returns: The number of scripts that succeeded.
    """
    count = scripts.run_approved(database_id)
    if count:
        lifecycle.record_use("Database", database_id)
    return count


@app.task(name=f"{TASK_NAME_PREFIX}.record_storage_use", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def record_storage_use(kind: str, pk: int) -> bool:
    """
    Record that a Database or FileStore is in use.

    :param kind: The SAM kind of the resource.
    :param pk: The primary key of the resource.
    :returns: True if the time of last use was updated.
    """
    return lifecycle.record_use(kind, pk)


@app.task(
    name=f"{TASK_NAME_PREFIX}.backup_database",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def backup_database(database_id: int) -> str:
    """
    Back up a single Database.

    :param database_id: The primary key of the Database.
    :returns: The object key of the backup, or an empty string if the Database is empty, is not ready, or no longer
        exists.
    """
    database = Database.objects.filter(pk=database_id).first()
    if database is None or not database.is_ready:
        return ""
    password = databases.owner_password_of(database)
    return back_up(str(database.database_name), database.owner_username, password)


@app.task(
    name=f"{TASK_NAME_PREFIX}.email_database_backup", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def email_database_backup(database_id: int) -> bool:
    """
    Email the owner of a Database a download link for a new backup, or for the final backup if its data was deleted.

    :param database_id: The primary key of the Database.
    :returns: True if the email was sent.
    """
    database = Database.objects.select_related("user_profile__user").filter(pk=database_id).first()
    if database is None:
        return False
    key = database.final_backup
    if database.is_ready:
        key = backup_database(database_id)
    if not key:
        logger.info("Database %s has nothing to back up", database_id)
        return False
    filename = f"{database.name}.sql.gz"
    url = infrastructure.storage.presigned_url(key, BACKUP_LINK_MINUTES * 60, filename)
    return notices.send(database, lambda: notices.backup_ready(database, url, BACKUP_LINK_MINUTES), private=True)


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_storage_data",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def delete_storage_data(kind: str, pk: int) -> bool:
    """
    Delete the data of a Database or FileStore whose lifecycle has ended.

    :param kind: The SAM kind of the resource.
    :param pk: The primary key of the resource.
    :returns: True if the data was deleted.
    """
    return lifecycle.delete_data(kind, pk)


@app.task(name=f"{TASK_NAME_PREFIX}.measure_storage", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def measure_storage() -> int:
    """
    Measure every Database and FileStore, and enforce their size limits.

    Owners are warned when their storage is nearly full, and Databases that have reached their limit are closed to new
    data. The task also marks as failed any script whose worker terminated while running it.

    Celery Beat runs the task every hour. It is also queued when a manifest changes a limit.

    :returns: The number of resources that were measured.
    """
    scripts.fail_lost_scripts()
    count = lifecycle.measure_databases() + lifecycle.measure_file_stores()
    logger.info("measured %s Databases and FileStores", count)
    return count


@app.task(
    name=f"{TASK_NAME_PREFIX}.check_storage_lifecycles", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def check_storage_lifecycles() -> int:
    """
    Send the deletion notices that are due, and queue the deletion of data whose lifecycle has ended.

    The task also clears the references to final backups whose retention period has expired. Celery Beat runs it every
    day.

    :returns: The number of deletions that were queued.
    """
    # pylint: disable=import-outside-toplevel
    from .queue import queue_delete_storage_data

    lifecycle.forget_final_backups()
    due = lifecycle.check_lifecycles()
    for kind, pk in due:
        queue_delete_storage_data(kind, pk)
    logger.info("queued the deletion of the data of %s Databases and FileStores", len(due))
    return len(due)


@app.task(name=f"{TASK_NAME_PREFIX}.backup_databases", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def backup_databases() -> int:
    """
    Queue a backup of every Database that is ready.

    Celery Beat runs the task every night.

    :returns: The number of backups that were queued.
    """
    # pylint: disable=import-outside-toplevel
    from .queue import queue_backup_database

    if not infrastructure.storage.ready:
        logger.warning("private storage is not ready. Backing up nothing.")
        return 0
    ids = list(Database.objects.filter(status=Database.StatusChoices.READY).values_list("pk", flat=True))
    for database_id in ids:
        queue_backup_database(database_id)
    logger.info("queued the backups of %s Databases", len(ids))
    return len(ids)


__all__ = [
    "backup_database",
    "backup_databases",
    "check_storage_lifecycles",
    "delete_storage_data",
    "email_database_backup",
    "measure_storage",
    "provision_database",
    "record_storage_use",
    "remove_database",
    "remove_files",
    "run_database_scripts",
]
