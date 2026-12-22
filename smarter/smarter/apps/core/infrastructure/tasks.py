"""
Celery tasks of the infrastructure app.

- :func:`sync_infrastructure_inventory`: Celery Beat, every few minutes. Discover the platform's
  Kubernetes cluster, i.e. the cluster, its add-ons, node groups, nodes, volumes, load balancers,
  ingresses and certificates, and reconcile the ledger with it. See
  :mod:`smarter.apps.core.infrastructure.services.inventory`.
"""

from smarter.apps.core.infrastructure.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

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
    Discover the platform's Kubernetes cluster, and reconcile the ledger with it.

    :returns: For each resource type that could be listed, the number of resources that exist,
        and of those recorded as created and destroyed.
    """
    logger.debug("called")
    return sync_inventory()


__all__ = ["sync_infrastructure_inventory"]
