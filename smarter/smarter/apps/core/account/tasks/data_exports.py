"""
Celery tasks for data exports, which a user starts with Download My Data in the user menu.

- :func:`create_data_export` creates one export and emails the user a link to it. It is queued by
  :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export`.
- :func:`delete_expired_data_exports` deletes the zip files whose links have expired. Celery Beat sends it.

The work itself is done in :mod:`smarter.apps.core.account.data_export.export`. No other code may queue these tasks,
e.g. with ``.delay()`` (ADR-030, rule 10).
"""

from smarter.apps.core.account.const import TASK_NAME_PREFIX
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@app.task(name=f"{TASK_NAME_PREFIX}.create_data_export", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def create_data_export(export_id: int) -> str:
    """
    Create a user's data export: a zip file of the manifests of every resource that they own.

    It calls :func:`smarter.apps.core.account.data_export.export.run_data_export`, which writes the manifests, saves the
    zip file to private storage and emails the user a link to it. Each step is recorded in the export's row, so that the
    web console can show the progress.

    The task isn't retried. A failure is recorded in the export, and the user can start another.
    :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export` queues the task.

    :param export_id: The id of the :class:`~smarter.apps.core.account.models.DataExport`.
    :returns: The export's status, e.g. ``succeeded``.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.data_export.export import run_data_export

    logger.info("export %s", export_id)
    export = run_data_export(export_id)
    return str(export.status)


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_expired_data_exports",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def delete_expired_data_exports() -> int:
    """
    Delete the zip files of data exports whose links have expired.

    It calls :func:`smarter.apps.core.account.data_export.export.delete_expired_data_exports`. Celery Beat sends the
    task every six hours. Private storage also deletes the files after a day, so this task removes them sooner and
    covers any that the storage service misses. It does nothing if private storage isn't ready.

    :returns: The number of zip files deleted.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.data_export.export import (
        delete_expired_data_exports as delete_expired,
    )

    if not infrastructure.storage.ready:
        logger.debug("private storage is not ready. Deleting nothing.")
        return 0
    deleted = delete_expired()
    logger.info("deleted %s expired data exports.", deleted)
    return deleted


__all__ = ["create_data_export", "delete_expired_data_exports"]
