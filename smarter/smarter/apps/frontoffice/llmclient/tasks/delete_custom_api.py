"""
The task that stops serving an LLMClient on a custom host, e.g. ``support.llmclients.example.com``.

An LLMClient loses its custom host when it is deleted, renamed or undeployed, or when its custom domain is detached or
replaced. The host's DNS record and ingress would otherwise remain. It is the counterpart of
:func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api.deploy_custom_api`. The app's receivers queue it with
:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_delete_custom_api`.
"""

from smarter.apps.core.infrastructure.services import is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .utils import delete_custom_host_resources

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


def is_served(hostname: str) -> bool:
    """
    Return whether a deployed LLMClient has a custom host.

    :param hostname: The custom host, ``<llmclient>.<custom domain>``.
    :returns: True if the LLMClient of the host's custom domain is deployed, and its custom host is this one.
    """
    # partition() splits the host at its first dot: the LLMClient's name, the dot, and the custom domain.
    _, _, domain_name = hostname.partition(".")
    deployed = LLMClient.objects.filter(deployed=True, custom_domain__domain_name=domain_name)
    for llmclient in deployed.select_related("custom_domain"):
        if llmclient.custom_host == hostname:
            return True
    return False


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_custom_api.delete_custom_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def delete_custom_api(hostname: str, zone_id: str, keep_ingress: bool = False) -> None:
    """
    Delete the A record of an LLMClient's former custom host, and its ingress, certificate and secret.

    The LLMClient may no longer exist, or may have another custom host now, so the task is given the host and the DNS
    zone. If a deployed LLMClient has the host again when the task runs, the task does nothing. An exception makes
    Celery retry it.

    :param hostname: The custom host, e.g. ``support.llmclients.example.com``.
    :param zone_id: The id of the custom domain's DNS zone, or an empty string if it has none.
    :param keep_ingress: Whether to delete only the A record, as for an LLMClient that is undeployed, which can be
        deployed again without a new certificate.
    """
    if not is_taskable():
        return
    if is_served(hostname):
        logger.info("%s is served again. Nothing to do. task_id: %s", hostname, delete_custom_api.request.id)
        return
    delete_custom_host_resources(hostname, zone_id, keep_ingress=keep_ingress)
