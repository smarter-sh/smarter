"""
Cleanup: the Celery task that deletes the ClusterIssuer of a deleted custom domain.

Each verified custom domain has a cert-manager ClusterIssuer, which issues the TLS certificates of its hosts
(:mod:`smarter.apps.core.customdomain.cluster_issuer`). A ClusterIssuer belongs to the cluster rather than to a
namespace, so nothing else removes it, not even deleting the environment's namespace.

When a CustomDomain is deleted, :func:`~smarter.apps.core.customdomain.receivers.custom_domain_deleted` calls
:func:`~smarter.apps.core.customdomain.tasks.queue.queue_delete_cluster_issuer`, which queues the task. Never call the
task's ``delay()`` (issue #1098).

The certificates that the issuer issued are not deleted here. Each belongs to the ingress of its host, and is deleted
with the ingress, by the resource that served on the host.
"""

from smarter.apps.core.customdomain.cluster_issuer import delete_cluster_issuer_of
from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.customdomain.models import CustomDomain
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
    Delete the ClusterIssuer of a deleted custom domain, unless another custom domain still needs it.

    The issuer is named after the domain name, so every CustomDomain of the same domain shares it, such as a domain and
    its clone. The task therefore keeps the issuer while a registered CustomDomain has the domain name. It checks when
    it runs, after the deletion is committed, so the issuer is deleted with the last of them.

    The task does nothing on a platform that does not create the issuers, where
    ``app_customdomain_tasks_create_cluster_issuer`` is False. Celery retries the task if it raises an exception, but
    not if it returns False.

    :param domain_name: The name of the deleted custom domain, e.g. ``example.com``.
    :returns: True if the issuer was deleted or did not exist. False if the infrastructure services are unavailable,
        the platform does not create issuers, another custom domain needs the issuer, or the cluster refused the
        request.
    """
    task_id = delete_cluster_issuer.request.id
    if not is_taskable():
        return False
    if not smarter_settings.app_customdomain_tasks_create_cluster_issuer:
        logger.info("skipped: this platform doesn't create custom domain issuers. task_id: %s", task_id)
        return False
    # only a registered domain has a DNS zone, and only a domain with a zone can have an issuer.
    others = CustomDomain.objects.filter(domain_name=domain_name).exclude(aws_hosted_zone_id="")
    if others.exists():
        logger.info("kept the ClusterIssuer of %s, which another custom domain uses. task_id: %s", domain_name, task_id)
        return False
    deleted = delete_cluster_issuer_of(domain_name)
    logger.info("deleted the ClusterIssuer of %s: %s task_id: %s", domain_name, deleted, task_id)
    return deleted
