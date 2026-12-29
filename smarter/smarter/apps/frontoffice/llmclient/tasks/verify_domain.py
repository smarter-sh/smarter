"""
The verification of a domain's DNS record: the record exists, and the domain resolves.

A new DNS record can take hours to propagate. :func:`check_domain` therefore checks a domain once, and returns whether
another check can help. Its caller queues the next check for later, so that no Celery worker is occupied while a record
propagates: :mod:`smarter.apps.frontoffice.llmclient.tasks.deploy_default_api` checks the default host of an LLMClient
every :data:`VERIFY_DOMAIN_INTERVAL` seconds, up to :data:`VERIFY_DOMAIN_MAX_ATTEMPTS` times, which is four hours.
"""

from enum import Enum
from typing import Optional

import dns.resolver

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import (
    llmclient_dns_failed,
    llmclient_dns_verified,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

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
            sender=check_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type=record_type,
            reason="it doesn't resolve",
            task_id=task_id,
        )
        return DomainCheck.PENDING
    except dns.resolver.Timeout:
        llmclient_dns_failed.send(
            sender=check_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type=record_type,
            reason="the DNS query timed out",
            task_id=task_id,
        )
        return DomainCheck.PENDING

    llmclient_dns_verified.send(
        sender=check_domain,
        llmclient=llmclient,
        domain_name=domain_name,
        record_type=record_type,
        addresses=addresses,
        task_id=task_id,
    )
    return DomainCheck.VERIFIED
