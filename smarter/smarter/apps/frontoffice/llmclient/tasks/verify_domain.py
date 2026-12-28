"""
The verification of a domain's DNS record: the record exists, and the domain resolves.

A new DNS record can take hours to propagate. :func:`check_domain` therefore checks a domain once, and returns whether
another check can help. Its callers queue the next check for later, so that no Celery worker is occupied while a record
propagates:

- :mod:`smarter.apps.frontoffice.llmclient.tasks.deploy_default_api` verifies the default host of an LLMClient.
- :func:`verify_domain` is a task that verifies any domain. Queue it with
  :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_verify_domain`, not with ``.delay()``.

Both check a domain every :data:`VERIFY_DOMAIN_INTERVAL` seconds, up to :data:`VERIFY_DOMAIN_MAX_ATTEMPTS` times, which
is four hours.
"""

from enum import Enum
from typing import Optional

import dns.resolver

from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import (
    llmclient_dns_failed,
    llmclient_dns_verification_initiated,
    llmclient_dns_verified,
    post_verify_domain,
    pre_verify_domain,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

VERIFY_DOMAIN_INTERVAL = 300
"""The number of seconds between two checks of a domain."""

VERIFY_DOMAIN_MAX_ATTEMPTS = 48
"""How many times a domain is checked before its verification fails."""


class DomainCheck(str, Enum):
    """The result of one check of a domain, which :func:`check_domain` returns."""

    VERIFIED = "verified"
    """The DNS record exists, and the domain resolves."""

    MISSING = "missing"
    """The DNS record, or its zone, does not exist, so another check cannot help."""

    PENDING = "pending"
    """The DNS record exists, but the domain does not resolve yet, so it is worth checking again later."""


def check_domain(
    domain_name: str,
    record_type: str = "A",
    hosted_zone_id: Optional[str] = None,
    task_id: Optional[str] = None,
    llmclient: Optional[LLMClient] = None,
) -> DomainCheck:
    """
    Check once whether a domain's DNS record exists, and whether the domain resolves.

    If the domain resolves, the function sends ``llmclient_dns_verified``. If the record exists but the domain does not
    resolve yet, or the query times out, it sends ``llmclient_dns_failed``.

    :param domain_name: The domain, as it exists in DNS (``infrastructure.dns.resolve_domain()``).
    :param record_type: The type of the DNS record, e.g. ``A``.
    :param hosted_zone_id: The id of the DNS zone that contains the record. The default is the zone of the environment's
        api domain.
    :param task_id: The id of the Celery task, for the log and the signals.
    :param llmclient: The LLMClient that the domain serves, if any, for the signals.
    :returns: The result, which tells the caller whether to check again.
    """
    if not hosted_zone_id:
        zone = infrastructure.dns.get_zone(smarter_settings.environment_api_domain)
        if zone is None:
            logger.warning("DNS zone of %s not found. task_id: %s", smarter_settings.environment_api_domain, task_id)
            return DomainCheck.MISSING
        hosted_zone_id = zone.id

    # 1. verify that the DNS record actually exists. If it doesn't then there's no point in checking again.
    dns_record = infrastructure.dns.get_record(hosted_zone_id, domain_name, record_type)
    if not dns_record:
        logger.warning("DNS record for domain %s not found. task_id: %s", domain_name, task_id)
        return DomainCheck.MISSING

    # 2. verify that the domain resolves
    try:
        addresses = {rdata.to_text() for rdata in dns.resolver.query(domain_name, record_type)}
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        llmclient_dns_failed.send(
            sender=verify_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type=record_type,
            reason="it doesn't resolve",
            task_id=task_id,
        )
        return DomainCheck.PENDING
    except dns.resolver.Timeout:
        llmclient_dns_failed.send(
            sender=verify_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type=record_type,
            reason="the DNS query timed out",
            task_id=task_id,
        )
        return DomainCheck.PENDING

    llmclient_dns_verified.send(
        sender=verify_domain,
        llmclient=llmclient,
        domain_name=domain_name,
        record_type=record_type,
        addresses=addresses,
        task_id=task_id,
    )
    return DomainCheck.VERIFIED


@app.task(
    name=f"{TASK_NAME_PREFIX}.verify_domain.verify_domain",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def verify_domain(
    domain_name: str,
    record_type="A",
    llmclient_id: Optional[int] = None,
    activate_llmclient: bool = False,
    hosted_zone_id: Optional[str] = None,
    task_id: Optional[str] = None,
    attempt: int = 0,
) -> Optional[bool]:
    """
    Verify that a domain resolves, and optionally mark its LLMClient as deployed.

    Each run makes one check. If the domain does not resolve yet, the task queues itself to run again in
    :data:`VERIFY_DOMAIN_INTERVAL` seconds, up to :data:`VERIFY_DOMAIN_MAX_ATTEMPTS` times. If the DNS record is
    missing, or the last attempt fails, the DNS verification status of the LLMClient is set to ``Failed``.

    :param domain_name: The domain.
    :param record_type: The type of the DNS record.
    :param llmclient_id: The id of the LLMClient that the domain serves, if any.
    :param activate_llmclient: Whether to set ``LLMClient.deployed`` once the domain is verified.
    :param hosted_zone_id: The id of the DNS zone that contains the record. The default is the zone of the environment's
        api domain.
    :param task_id: The id of the first run's Celery task, for the log and the signals. The default is this run's.
    :param attempt: How many checks were already made.
    :returns: True if the domain is verified, None if another check was queued, and False if the verification failed or
        the DNS service is not ready.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

    if not is_taskable():
        return False
    task_id = task_id or verify_domain.request.id
    llmclient = LLMClient.objects.filter(pk=llmclient_id).first() if llmclient_id else None
    if attempt == 0:
        pre_verify_domain.send(sender=verify_domain, domain_name=domain_name, record_type=record_type, task_id=task_id)
        llmclient_dns_verification_initiated.send(
            sender=verify_domain, llmclient=llmclient, domain_name=domain_name, record_type=record_type, task_id=task_id
        )
    logger.info(
        "Attempt %s of %s to verify domain %s task_id: %s",
        attempt + 1,
        VERIFY_DOMAIN_MAX_ATTEMPTS,
        domain_name,
        task_id,
    )

    resolved_domain_name = infrastructure.dns.resolve_domain(domain_name)
    result = check_domain(
        resolved_domain_name,
        record_type=record_type,
        hosted_zone_id=hosted_zone_id,
        task_id=task_id,
        llmclient=llmclient,
    )

    if result == DomainCheck.PENDING and attempt + 1 < VERIFY_DOMAIN_MAX_ATTEMPTS:
        # check again later, without blocking this worker while the DNS record propagates.
        queue.queue_verify_domain(
            domain_name,
            record_type,
            llmclient_id,
            activate_llmclient,
            hosted_zone_id,
            task_id,
            attempt=attempt + 1,
            countdown=VERIFY_DOMAIN_INTERVAL,
        )
        return None

    if result != DomainCheck.VERIFIED:
        if llmclient:
            llmclient_dns_failed.send(
                sender=verify_domain,
                llmclient=llmclient,
                domain_name=domain_name,
                record_type=record_type,
                reason=f"it still doesn't resolve after {attempt + 1} attempts",
                task_id=task_id,
            )
            llmclient.dns_verification_status = LLMClient.DnsVerificationStatusChoices.FAILED
            llmclient.save(asynchronous=True)
        post_verify_domain.send(
            sender=verify_domain,
            domain_name=domain_name,
            record_type=record_type,
            verified=False,
            attempts=attempt + 1,
            task_id=task_id,
        )
        return False

    # if this domain is associated with a LLMClient then we should ensure that it is activated
    if activate_llmclient and llmclient and not llmclient.deployed:
        llmclient.deployed = True
        llmclient.save(asynchronous=True)
        logger.info("LLMClient %s has been deployed to %s task_id: %s", llmclient.name, domain_name, task_id)

    post_verify_domain.send(sender=verify_domain, domain_name=domain_name, record_type=record_type, task_id=task_id)
    return True
