"""
Celery tasks that create, change, back up, measure and delete the storage of users' apps (ADR-054).

They run in the operational worker, which may write the platform's private bucket. Each is queued by a function of
:mod:`smarter.apps.backoffice.storage.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10), or sent by Celery Beat.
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
"""How long the link to a backup works."""


@app.task(
    name=f"{TASK_NAME_PREFIX}.provision_database",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def provision_database(database_id: int) -> bool:
    """
    Create a Database's database, logins, Secrets and SqlConnection.

    :param database_id: The Database's id.
    :returns: True if it is ready, False if it needs something of its owner first, or it is gone.
    :raises AppStorageError: If the database server refuses, so that the task tries again.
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
    Delete the database of a Database that was deleted, after a final backup.

    :param database_name: The database's name on its server.
    :returns: The key of the final backup, or empty if it held nothing.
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
    Remove the files of a FileStore that was deleted.

    :param folder: Its folder in the private bucket.
    :returns: The folder that holds them for a month, or empty if there were none.
    """
    return files.remove(folder)


@app.task(name=f"{TASK_NAME_PREFIX}.run_database_scripts", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def run_database_scripts(database_id: int) -> int:
    """
    Run a Database's approved SQL scripts, in order.

    It isn't retried: a script that failed waits for the person.

    :param database_id: The Database's id.
    :returns: How many succeeded.
    """
    count = scripts.run_approved(database_id)
    if count:
        lifecycle.record_use("Database", database_id)
    return count


@app.task(name=f"{TASK_NAME_PREFIX}.record_storage_use", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def record_storage_use(kind: str, pk: int) -> bool:
    """
    Record that a Database or a FileStore is in use.

    :param kind: Its SAM kind.
    :param pk: Its id.
    :returns: True if it was recorded.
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
    Back up one Database.

    :param database_id: The Database's id.
    :returns: The backup's key, or empty if there was nothing to back up.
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
    Email a Database's owner a link to a new backup, or to the final one if its data was deleted.

    :param database_id: The Database's id.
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
    Delete the data of a Database or a FileStore whose lifecycle has ended.

    :param kind: Its SAM kind.
    :param pk: Its id.
    :returns: True if the data was deleted.
    """
    return lifecycle.delete_data(kind, pk)


@app.task(name=f"{TASK_NAME_PREFIX}.measure_storage", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def measure_storage() -> int:
    """
    Measure every Database and FileStore, warn the owners of those that are nearly full, and close those that are full.

    Celery Beat runs it every hour, and a manifest that changes a limit queues it.

    :returns: How many were measured.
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
    Tell owners that their data will be deleted, and queue the deletion of the data whose time has come.

    Celery Beat runs it every day.

    :returns: How many deletions were queued.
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
    Queue a backup of every Database.

    Celery Beat runs it every night.

    :returns: How many were queued.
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
