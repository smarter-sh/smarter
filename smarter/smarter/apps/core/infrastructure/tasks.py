"""
The Celery task of the infrastructure app, which keeps the ledger consistent with the Kubernetes cluster.

Parts of the cluster change without the platform: the autoscaler adds and removes nodes, and cert-manager issues
certificates. No infrastructure service handles those changes, so no signal records them in the ledger.
:func:`sync_infrastructure_inventory` closes the gap. Celery Beat schedules it every 15 minutes, on the infrastructure
queue, whose worker has the permissions to read the cluster.

The work itself is in :mod:`smarter.apps.core.infrastructure.services.inventory`, which ``manage.py
sync_infrastructure_inventory`` also runs.
"""

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .const import TASK_NAME_PREFIX
from .services.inventory import sync_inventory

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.sync_infrastructure_inventory",
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def sync_infrastructure_inventory() -> dict[str, dict[str, int]]:
    """
    Discover the resources of the platform's Kubernetes cluster, and reconcile the ledger with them.

    It only reads the cloud and the cluster. It writes to the database, through the resource signals that
    :func:`~smarter.apps.core.infrastructure.services.inventory.sync_inventory` sends.

    :returns: For each resource type that could be listed, a dict of three counts: ``found``, the resources that exist,
        and ``created`` and ``destroyed``, the changes that were recorded in the ledger.
    """
    logger.debug("called")
    return sync_inventory()


__all__ = ["sync_infrastructure_inventory"]
