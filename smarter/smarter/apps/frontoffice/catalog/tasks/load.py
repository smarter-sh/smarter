"""
Celery tasks that load Catalogs' contents from their sources (issue #1322).

- :func:`load_catalog_task` loads one Catalog's contents, and records the result in it
  (:func:`~smarter.apps.frontoffice.catalog.sources.load_catalog`). It is queued when a manifest names a new or
  changed source.
- :func:`load_due_catalogs` queues a load of every Catalog whose next load is due. Celery Beat runs it every five
  minutes, the shortest ``refreshMinutes`` that a source may have.

A source that can't be read is recorded in the Catalog's ``load_error``. It is not an error of the task, so the
tasks do not retry: the next load is at the Catalog's next interval. Each task is queued by a function of
:mod:`smarter.apps.frontoffice.catalog.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10), or sent by Celery
Beat.
"""

from typing import Optional

from django.db.models import Q
from django.utils import timezone

from smarter.apps.frontoffice.catalog.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.sources import load_catalog
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@app.task(name=f"{TASK_NAME_PREFIX}.load_catalog_task", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def load_catalog_task(catalog_id: int) -> Optional[bool]:
    """
    Load a Catalog's contents from its source, and record the result in the Catalog.

    :param catalog_id: The id of the Catalog.
    :returns: True if the contents were loaded, False if the load failed or the Catalog has no source, or ``None``
        if the Catalog doesn't exist.
    """
    catalog = Catalog.objects.select_related("user_profile").filter(pk=catalog_id).first()
    if catalog is None:
        logger.warning("Catalog %s does not exist.", catalog_id)
        return None
    loaded = load_catalog(catalog)
    return loaded


@app.task(name=f"{TASK_NAME_PREFIX}.load_due_catalogs", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def load_due_catalogs() -> int:
    """
    Queue a load of every Catalog with a source whose next load is due, or was never scheduled.

    Celery Beat runs it every five minutes.

    :returns: How many loads were queued.
    """
    # pylint: disable=import-outside-toplevel
    from .queue import queue_load_catalog

    now = timezone.now()
    due = Q(next_load_at__isnull=True) | Q(next_load_at__lte=now)
    catalogs = Catalog.objects.filter(source__isnull=False).filter(due)
    count = 0
    for catalog in catalogs:
        if queue_load_catalog(catalog):
            count += 1
    logger.debug("queued the loads of %s Catalogs.", count)
    return count


__all__ = ["load_catalog_task", "load_due_catalogs"]
