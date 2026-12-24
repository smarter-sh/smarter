"""
Celery tasks for users' data exports: Download My Data in the user menu.

Each is queued by a function of :mod:`smarter.apps.core.account.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10),
or sent by Celery Beat.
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
    Top-level Celery task for a user's data export: Download My Data in the user menu.

    Runs :func:`smarter.apps.core.account.data_export.export.run_data_export`, which writes the manifest of every
    resource that the user owns, zips them, saves the zip file to private storage, and emails the user a
    link to it, recording each step in the export's row for the web console. It is not retried: a failure
    is recorded in the export, and the user can start another.

    :param export_id: The id of the :class:`~smarter.apps.core.account.models.DataExport`.
    :returns: The export's status, e.g. ``succeeded``.

    Queued by :func:`~smarter.apps.core.account.tasks.queue.queue_create_data_export`.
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
    Top-level Celery task for deleting the zip files of data exports whose links have expired.

    Calls :func:`smarter.apps.core.account.data_export.export.delete_expired_data_exports`. Scheduled every six hours via
    Celery Beat. Private storage deletes them after a day as well, so this catches what that misses.

    :returns: How many zip files were deleted.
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
