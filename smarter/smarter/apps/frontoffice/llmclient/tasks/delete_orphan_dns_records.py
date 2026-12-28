"""
A daily task that deletes the DNS records of LLMClients that no longer exist.

Deploying an LLMClient creates an A record for its default host, e.g. ``example.3141-5926-5359.api.example.com``, in the
DNS zone of the environment's api domain. Deleting the LLMClient deletes the record, unless that task fails or never
runs. :func:`delete_orphan_dns_records` finds and deletes the records that remain. Celery Beat runs it
(:mod:`smarter.workers.celerybeat`), and ``manage.py delete_orphan_dns_records --dry-run`` lists the records without
deleting them.

**Safeguards**

The task deletes real DNS records, so it is conservative:

- It runs only in the AWS environments, e.g. ``alpha`` and ``prod``. Local environments share one api domain, and the
  database of one developer does not contain the LLMClients of the others.
- It considers only A records whose name is exactly ``<label>.<account number>.<api domain>``, the form of an
  LLMClient's default host. The hosts of another environment, e.g. ``example.3141-5926-5359.alpha.api.example.com`` in
  the zone of ``api.example.com``, have more labels and do not match.
- A host that an LLMClient or an LLMHost uses is kept, whether or not it is deployed. The ingresses of LLMHosts have
  hosts of the same form, in the same zone.
- It deletes nothing if the database has no LLMClients, or if the host of a resource cannot be determined, because
  records that are in use would then appear to be orphaned.
- It deletes at most :data:`MAX_DELETIONS_PER_RUN` records per run.
"""

import re

from smarter.apps.core.infrastructure.services import (
    DNSService,
    infrastructure,
    is_taskable,
)
from smarter.apps.core.infrastructure.services.dns import normalize_name
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

MAX_DELETIONS_PER_RUN = 50
"""The maximum number of records that one run deletes.

The next runs delete the rest.
"""

HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
"""A regular expression for one label of a host name, as RFC 1034 defines it.

The wildcard ``*`` does not match.
"""

ACCOUNT_NUMBER = r"\d{4}-\d{4}-\d{4}"
"""A regular expression for an account number, e.g. ``3141-5926-5359``."""


class OrphanDNSRecordsError(Exception):
    """The hosts that are in use could not be determined, so no record can be considered orphaned."""


def api_domain() -> str:
    """
    Return the domain whose DNS zone contains the default hosts of LLMClients.

    :returns: The environment's api domain, normalized, e.g. ``api.example.com``.
    """
    return normalize_name(smarter_settings.environment_api_domain)


def host_pattern(domain: str) -> re.Pattern:
    """
    Return the pattern of the default hosts in a domain: ``<label>.<account number>.<domain>``.

    :param domain: The environment's api domain, e.g. ``api.example.com``.
    :returns: A pattern that matches the complete name of a record.
    """
    return re.compile(rf"^{HOST_LABEL}\.{ACCOUNT_NUMBER}\.{re.escape(domain)}$")


def live_hosts() -> set[str]:
    """
    Return the default hosts of all LLMClients and LLMHosts, whether or not they are deployed.

    :returns: The hosts, normalized, e.g. ``example.3141-5926-5359.api.example.com``.
    :raises OrphanDNSRecordsError: If there are no LLMClients, or the host of a resource cannot be determined.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.llmhost.models import LLMHost
    from smarter.apps.backoffice.llmhost.services.service import LLMHostService

    llmclients = list(LLMClient.objects.select_related("user_profile__account"))
    if not llmclients:
        raise OrphanDNSRecordsError("the database has no LLMClients.")
    hosts: set[str] = set()
    try:
        for llmclient in llmclients:
            hosts.add(normalize_name(llmclient.default_host))
        for llmhost in LLMHost.objects.select_related("user_profile__account"):
            hosts.add(normalize_name(LLMHostService.default_hostname(llmhost, LLMHostService.base_name(llmhost))))
    # pylint: disable=broad-except
    except Exception as e:
        raise OrphanDNSRecordsError(f"the host of a resource could not be computed: {e}") from e
    return hosts


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_orphan_dns_records.delete_orphan_dns_records",
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def delete_orphan_dns_records(dry_run: bool = False) -> list[str]:
    """
    Delete the A records of default hosts that no LLMClient or LLMHost uses.

    This is a Celery task. ``manage.py delete_orphan_dns_records`` calls it directly, to run it synchronously. The
    module's documentation lists its safeguards. It does nothing outside the AWS environments, or if the DNS service or
    the zone is not available.

    :param dry_run: Whether only to find and log the records, without deleting them.
    :returns: The names of the records that were deleted, or that would be deleted if it is a dry run.
    """
    if smarter_settings.environment not in SmarterEnvironments.aws_environments:
        logger.info("skipped: the %s environment shares its DNS zone.", smarter_settings.environment)
        return []
    if not is_taskable():
        return []

    domain = api_domain()
    dns = infrastructure.dns
    zone = dns.get_zone(domain)
    if zone is None:
        logger.warning("DNS zone not found for %s. Nothing to do.", domain)
        return []
    try:
        live = live_hosts()
    except OrphanDNSRecordsError as e:
        logger.error("deleted nothing: %s", e)
        return []

    orphans = _orphaned_records(dns, zone.id, domain, live)
    if dry_run:
        for name in orphans:
            logger.info("dry run: would delete the orphaned A record %s", name)
        return orphans

    deleted = _delete_records(dns, zone.id, orphans)
    return deleted


def _orphaned_records(dns: DNSService, zone_id: str, domain: str, live: set[str]) -> list[str]:
    """
    Return the names of a zone's A records that have the form of a default host, and that nothing uses.

    :param dns: The DNS service of the cloud provider.
    :param zone_id: The id of the zone of the environment's api domain.
    :param domain: The environment's api domain.
    :param live: The hosts that are in use, from :func:`live_hosts`.
    :returns: The names, sorted, at most :data:`MAX_DELETIONS_PER_RUN`.
    """
    pattern = host_pattern(domain)
    orphans = sorted(
        record.name
        for record in dns.list_records(zone_id)
        if record.type == "A" and pattern.match(record.name) and record.name not in live
    )
    if len(orphans) > MAX_DELETIONS_PER_RUN:
        logger.warning(
            "found %s orphaned A records in %s. Deleting the first %s; the next runs delete the rest.",
            len(orphans),
            domain,
            MAX_DELETIONS_PER_RUN,
        )
        orphans = orphans[:MAX_DELETIONS_PER_RUN]
    return orphans


def _delete_records(dns: DNSService, zone_id: str, orphans: list[str]) -> list[str]:
    """
    Delete A records from a zone.

    If one cannot be deleted, the error is logged, and the others are still deleted.

    :param dns: The DNS service of the cloud provider.
    :param zone_id: The id of the zone.
    :param orphans: The names of the records.
    :returns: The names of the records that were deleted.
    """
    deleted = []
    for name in orphans:
        try:
            if dns.delete_record(zone_id, name, "A"):
                deleted.append(name)
                logger.info("deleted the orphaned A record %s from zone %s", name, zone_id)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("failed to delete the orphaned A record %s: %s", name, e)
    return deleted


__all__ = ["MAX_DELETIONS_PER_RUN", "OrphanDNSRecordsError", "delete_orphan_dns_records", "live_hosts"]
