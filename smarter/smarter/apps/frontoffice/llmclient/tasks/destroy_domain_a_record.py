"""
The task that deletes the A record of a host.

:mod:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api` and
:mod:`~smarter.apps.frontoffice.llmclient.tasks.delete_default_api`, which are tasks themselves, call
:func:`destroy_domain_A_record` directly, so that it runs synchronously. Other code queues it with
:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_destroy_domain_A_record`.
"""

from typing import Optional

from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.signals import (
    post_destroy_domain_A_record,
    pre_destroy_domain_A_record,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.destroy_domain_a_record.destroy_domain_A_record",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def destroy_domain_A_record(hostname: str, api_host_domain: str, task_id: Optional[str] = None) -> None:
    """
    Delete the A record of a host from the DNS zone of its parent domain.

    A record that does not exist is not an error, so the task can be repeated. If the zone does not exist, an error is
    logged. In both cases, ``post_destroy_domain_A_record`` is still sent. The task does nothing if the DNS service is
    not ready.

    :param hostname: The host.
    :param api_host_domain: The domain whose DNS zone contains the record, e.g. the environment's api domain.
    :param task_id: The id of the calling Celery task, for the log and the signals.
    """
    if not is_taskable():
        return

    pre_destroy_domain_A_record.send(
        sender=destroy_domain_A_record, hostname=hostname, api_host_domain=api_host_domain, task_id=task_id
    )

    dns = infrastructure.dns
    hostname = dns.resolve_domain(hostname)
    api_host_domain = dns.resolve_domain(api_host_domain)
    logger.info("%s task_id: %s", hostname, task_id)

    # locate the DNS zone of the customer API domain. If it doesn't exist, neither does the record.
    zone = dns.get_zone(api_host_domain)
    if zone is None:
        logger.error("DNS zone not found for %s. Nothing to do, returning. task_id: %s", api_host_domain, task_id)
    elif dns.delete_record(zone.id, hostname, "A"):
        logger.info("deleted the A record of %s from zone %s task_id: %s", hostname, zone.id, task_id)
    else:
        # a delete that finds the record already gone is the expected, idempotent outcome, not an error (#1150).
        logger.info("no A record for %s, so there is nothing to delete. task_id: %s", hostname, task_id)
    post_destroy_domain_A_record.send(
        sender=destroy_domain_A_record, hostname=hostname, api_host_domain=api_host_domain, task_id=task_id
    )
