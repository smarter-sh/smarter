"""
The one place that queues the catalog app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else, the tasks themselves included (ADR-030, rule 10). So this module is where to
look for what queues a task, and the one place that a test patches so that nothing reaches a real worker, which would
read the operator's systems. Celery Beat sends ``load_due_catalogs`` by its name.
"""

from django.db import transaction

from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .load import load_catalog_task

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def queue_load_catalog(catalog: Catalog) -> bool:
    """
    Queue :func:`~smarter.apps.frontoffice.catalog.tasks.load.load_catalog_task`, which loads a Catalog's contents.

    Only a Catalog with a source is loaded: one whose manifest lists its contents has nothing to load. The broker
    calls it when a manifest names a new or changed source, and
    :func:`~smarter.apps.frontoffice.catalog.tasks.load.load_due_catalogs` for each Catalog whose next load is due.
    It is queued once the current transaction commits, so that the worker finds the Catalog as it was saved.

    :param catalog: The Catalog.
    :returns: True if the load was queued, False if the Catalog has no source.
    """
    if catalog.source is None:
        logger.debug("Catalog %s has no source: not loading it.", catalog.pk)
        return False
    catalog_id = catalog.pk
    transaction.on_commit(lambda: load_catalog_task.delay(catalog_id))
    return True


__all__ = ["queue_load_catalog"]
