"""
Celery task that deletes a custom domain's cert-manager ClusterIssuer, once the custom domain is deleted.

Each custom domain has a ClusterIssuer, which issues the TLS certificates of the hosts on it (see
:mod:`smarter.apps.core.customdomain.cluster_issuer`). A ClusterIssuer is cluster-scoped, so nothing deletes it
with the environment's namespace: this task deletes it when its custom domain is deleted. The certificates
that it issued belong to each host's ingress, and are deleted with it, by the resource that served on the host.

Usage
-----

Queue it with :func:`smarter.apps.core.customdomain.tasks.queue.queue_delete_cluster_issuer`, never with ``.delay()``
(issue #1098):

    queue_delete_cluster_issuer(domain_name)
"""

from smarter.apps.core.customdomain.cluster_issuer import delete_cluster_issuer_of
from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.infrastructure.services import is_taskable
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_cluster_issuer.delete_cluster_issuer",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def delete_cluster_issuer(domain_name: str) -> bool:
    """
    Delete the ClusterIssuer of a custom domain that was deleted.

    One that does not exist counts as deleted.

    :param domain_name: The custom domain, e.g. ``example.com``.
    :returns: True if it was deleted, False if the infrastructure services are not available, or the cluster
        refused.
    """
    task_id = delete_cluster_issuer.request.id
    if not is_taskable():
        return False
    if not smarter_settings.app_customdomain_tasks_create_cluster_issuer:
        logger.info("skipped: this platform doesn't create custom domain issuers. task_id: %s", task_id)
        return False
    deleted = delete_cluster_issuer_of(domain_name)
    logger.info("deleted the ClusterIssuer of %s: %s task_id: %s", domain_name, deleted, task_id)
    return deleted
