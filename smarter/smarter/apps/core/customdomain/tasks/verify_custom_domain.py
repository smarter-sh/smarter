"""
Celery tasks for verifying custom domains.

A custom domain is verified when it is delegated to Smarter and it can issue TLS certificates,
which takes two steps, checked in order:

1. **NS delegation**: the domain's public NS records include one of the name servers of its
   DNS zone, e.g. an AWS Route53 hosted zone, i.e. the customer has delegated the domain to Smarter.
2. **Certificate issuer**: the domain's cert-manager ClusterIssuer exists and is Ready (see
   :mod:`smarter.apps.core.customdomain.cluster_issuer`). The task creates it, or updates it, on each check
   after step 1. Its DNS-01 challenges are answered in the domain's own zone, so it can only issue
   certificates once the domain is delegated. This step is skipped when
   ``smarter_settings.app_customdomain_tasks_create_cluster_issuer`` is False.

https itself is served by each resource that uses the domain, e.g. an LLMClient on its own subdomain,
``<llmclient>.<domain>``, with its own ingress, and its own certificate from the domain's issuer: one
certificate per host, never a wildcard. The resource's deployment handles that, not the custom domain's
verification: once the domain is verified, the task sends
:data:`~smarter.apps.core.customdomain.signals.custom_domain_verified`, and each resource's receiver deploys it.

Main Tasks
----------

- verify_custom_domain(hosted_zone_id, sleep_interval=None, max_attempts=None):
    Checks the steps once. If a step is not complete, it records why in the custom domain's
    ``verification_message``, and schedules itself to check again, until ``max_attempts``.

The custom domain's ``verification_status`` is Verifying while it is checked, Verified, with
``verified_at``, once its issuer is Ready, and Failed if it is still not verified after the last attempt.
A domain that is already Verified stays Verified while it is re-verified, until it fails.

Signals
-------

- pre_verify_custom_domain: Sent before custom domain verification begins.
- post_verify_custom_domain: Sent after custom domain verification is completed.
- custom_domain_verified: Sent when the domain is verified, for the resources that serve on it.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Usage
-----

Queue it with :func:`smarter.apps.core.customdomain.tasks.queue.queue_verify_custom_domain`, never with ``.delay()`` (issue #1098):

    queue_verify_custom_domain(hosted_zone_id, sleep_interval, max_attempts)

Raises
------

CustomDomainTaskError
    If the DNS zone does not exist.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
"""

from typing import Optional

import dns.resolver

from smarter.apps.core.account.models import Account, AccountContact
from smarter.apps.core.customdomain.cluster_issuer import (
    apply_cluster_issuer,
    cluster_issuer_ready,
)
from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.customdomain.exceptions import CustomDomainTaskError
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import (
    custom_domain_verified,
    post_verify_custom_domain,
    pre_verify_custom_domain,
)
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.core.infrastructure.services.dns import normalize_name
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING]
)

Status = CustomDomain.VerificationStatusChoices


@app.task(
    name=f"{TASK_NAME_PREFIX}.verify_custom_domain.verify_custom_domain",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def verify_custom_domain(
    hosted_zone_id: Optional[str] = None,
    sleep_interval: Optional[int] = None,
    max_attempts: Optional[int] = None,
    attempt: int = 0,
    task_id: Optional[str] = None,
    custom_domain_id: Optional[int] = None,
) -> Optional[bool]:
    """
    Verify that the custom domain of a DNS zone is delegated to Smarter, and that its certificate issuer is Ready.

    Each run checks the verification steps once, in order. If a step is not complete, the task
    records why, and schedules itself to check again in sleep_interval seconds, up to max_attempts
    times, rather than sleeping, so that it never blocks a Celery worker while DNS changes.

    Parameters
    ----------
    hosted_zone_id : str, optional
        The id of the DNS zone of the custom domain, e.g. an AWS Route53 hosted zone.
    custom_domain_id : int, optional
        The id of the custom domain, in place of its DNS zone. A custom domain that has no
        DNS zone, because it has not been registered with ``smarter deploy``, fails at once.
    sleep_interval : int, optional
        The interval in seconds between verification attempts. Default is 1800 (30 minutes).
    max_attempts : int, optional
        The maximum number of verification attempts. Default is calculated for 24 hours.
    attempt : int, optional
        The number of checks already made. The task passes it when it schedules itself again.
    task_id : str, optional
        The id of the first run, for logging and signals.

    Returns
    -------
    bool or None
        True if the domain is verified, False if it is not after max_attempts checks, and None
        if it will be checked again.
    """
    from smarter.apps.core.customdomain.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    task_id = task_id or verify_custom_domain.request.id
    if not hosted_zone_id:
        hosted_zone_id = _hosted_zone_id_of(custom_domain_id, task_id)
        if hosted_zone_id is None:
            return False
    if not is_taskable():
        return False
    hours = 24
    sleep_interval = sleep_interval or 1800
    max_attempts = max_attempts or int(hours * (3600 / sleep_interval))

    zone = infrastructure.dns.get_zone_by_id(hosted_zone_id)
    if zone is None:
        raise CustomDomainTaskError(f"DNS zone {hosted_zone_id} does not exist.")
    domain_name = zone.name
    custom_domain = CustomDomain.objects.filter(aws_hosted_zone_id=hosted_zone_id).first()

    if attempt == 0:
        pre_verify_custom_domain.send(
            sender=verify_custom_domain, hosted_zone_id=hosted_zone_id, domain_name=domain_name, task_id=task_id
        )
        if custom_domain and not custom_domain.is_verified:
            custom_domain.set_verification_status(Status.VERIFYING, "Verification has started.")
    logger.info(
        "%s %s Attempt: %s of %s task_id: %s",
        hosted_zone_id,
        domain_name,
        attempt + 1,
        max_attempts,
        task_id,
    )

    blocker = _verification_blocker(hosted_zone_id, domain_name, task_id)
    if blocker is None:
        _verified(custom_domain, hosted_zone_id, domain_name, task_id)
        return True

    logger.info("%s is not verified yet: %s task_id %s", domain_name, blocker, task_id)
    if attempt + 1 < max_attempts:
        if custom_domain and not custom_domain.is_verified:
            custom_domain.set_verification_status(Status.VERIFYING, blocker)
        # check again later, without blocking this worker while DNS changes.
        queue.queue_verify_custom_domain(
            hosted_zone_id,
            sleep_interval=sleep_interval,
            max_attempts=max_attempts,
            attempt=attempt + 1,
            task_id=task_id,
            countdown=sleep_interval,
        )
        return None

    _failed(
        custom_domain,
        hosted_zone_id,
        domain_name,
        blocker,
        f"{max_attempts} attempts over a period of {hours} hours",
        task_id,
    )
    return False


def _hosted_zone_id_of(custom_domain_id: Optional[int], task_id: Optional[str]) -> Optional[str]:
    """
    Return the id of a custom domain's DNS zone, for a run that names the domain rather than its zone.

    A domain that isn't found, or that has no DNS zone because it is not registered, can't be verified: the latter
    is marked Failed, with why.

    :param custom_domain_id: The id of the custom domain, or None.
    :param task_id: The id of the first run, for the log.
    :returns: The DNS zone's id, or None if the domain can't be verified.
    """
    custom_domain = None
    if custom_domain_id is not None:
        custom_domain = CustomDomain.objects.filter(pk=custom_domain_id).first()
    if custom_domain is None:
        logger.error("custom domain %s not found. task_id: %s", custom_domain_id, task_id)
        return None
    if not custom_domain.aws_hosted_zone_id:
        # nothing can be verified, and nothing will change, until the domain is registered.
        message = (
            f"{custom_domain.domain_name} has no DNS zone, because it is not registered. "
            "Run smarter deploy to register it."
        )
        logger.warning("%s task_id: %s", message, task_id)
        custom_domain.set_verification_status(Status.FAILED, message)
        return None
    hosted_zone_id = str(custom_domain.aws_hosted_zone_id)
    return hosted_zone_id


def _verified(
    custom_domain: Optional[CustomDomain], hosted_zone_id: str, domain_name: str, task_id: Optional[str]
) -> None:
    """
    Record that a domain is verified, tell the resources that serve on it, and notify its owner.

    :param custom_domain: The custom domain of the DNS zone, or None if the zone is not a custom domain's.
    :param hosted_zone_id: The id of the DNS zone.
    :param domain_name: The domain.
    :param task_id: The id of the first run, for the log and the signal.
    """
    if custom_domain:
        custom_domain.set_verification_status(Status.VERIFIED)
        # the resources that serve on the domain, e.g. an LLMClient, deploy themselves on it.
        custom_domain_verified.send(sender=verify_custom_domain, custom_domain_id=custom_domain.pk)
        _notify(
            custom_domain,
            subject=f"Domain Verification for {domain_name} Successful",
            body=(
                f"Your domain {domain_name} has been verified: its DNS is delegated to Smarter, and it "
                "can issue the TLS certificates of the hosts on it.\n\n"
                "Your custom domain is now active and ready to use.\n"
                f"If you have any questions, please contact {smarter_settings.platform_branding_support_email}."
            ),
        )
    else:
        logger.info("domain %s is not a custom domain.", domain_name)
    post_verify_custom_domain.send(
        sender=verify_custom_domain,
        hosted_zone_id=hosted_zone_id,
        domain_name=domain_name,
        verified=True,
        task_id=task_id,
    )


def _failed(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    custom_domain: Optional[CustomDomain],
    hosted_zone_id: str,
    domain_name: str,
    blocker: str,
    attempts: str,
    task_id: Optional[str],
) -> None:
    """
    Record that a domain failed verification after its last check, and notify its owner why.

    :param custom_domain: The custom domain of the DNS zone, or None if the zone is not a custom domain's.
    :param hosted_zone_id: The id of the DNS zone.
    :param domain_name: The domain.
    :param blocker: Why the domain is not verified.
    :param attempts: How many checks were made, and over how long, for the owner, e.g. ``48 attempts over a period
        of 24 hours``.
    :param task_id: The id of the first run, for the signal.
    """
    if custom_domain:
        custom_domain.set_verification_status(Status.FAILED, blocker)
        _notify(
            custom_domain,
            subject=f"Domain Verification Failure for {domain_name}",
            body=(
                f"We were unable to verify your domain {domain_name}: {blocker}\n\n"
                f"We made {attempts} to verify the domain.\n"
                f"If you have any questions, please contact {smarter_settings.platform_branding_support_email}."
            ),
        )
    post_verify_custom_domain.send(
        sender=verify_custom_domain,
        hosted_zone_id=hosted_zone_id,
        domain_name=domain_name,
        verified=False,
        blocker=blocker,
        task_id=task_id,
    )


def _verification_blocker(hosted_zone_id: str, domain_name: str, task_id: Optional[str]) -> Optional[str]:
    """
    Check the verification steps in order.

    :returns: Why the first incomplete step is not complete, or None if the domain is verified.
    """
    if not _ns_records_verified(hosted_zone_id, domain_name, task_id):
        ns_records = infrastructure.dns.get_name_servers(hosted_zone_id)
        return (
            f"The NS records of {domain_name} are not delegated to Smarter yet. "
            f"Add these NS records to your root domain's DNS settings: {', '.join(ns_records)}"
        )
    if not smarter_settings.app_customdomain_tasks_create_cluster_issuer:
        return None
    # idempotent: a check after the delegation creates the issuer, and a later one finds it, or repairs it.
    apply_cluster_issuer(domain_name, hosted_zone_id)
    if not cluster_issuer_ready(domain_name):
        return f"The certificate issuer of {domain_name} is not ready yet."
    return None


def _ns_records_verified(hosted_zone_id: str, domain_name: str, task_id: Optional[str]) -> bool:
    """Check once whether the domain's public NS records include one of its DNS zone's name servers."""
    try:
        dns_ns_records = {normalize_name(rdata.to_text()) for rdata in dns.resolver.query(domain_name, "NS")}
    except dns.resolver.NXDOMAIN:
        logger.warning("domain %s does not exist.", domain_name)
        return False
    except dns.resolver.Timeout:
        logger.warning("timeout exceeded while querying the domain %s.", domain_name)
        return False
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("unexpected error while querying domain %s: %s", domain_name, str(e))
        return False

    name_servers = infrastructure.dns.get_name_servers(hosted_zone_id)
    for i, name_server in enumerate(name_servers, start=1):
        logger.info(
            "checking name server %s (%s of %s) against DNS NS records %s task_id: %s",
            name_server,
            i,
            len(name_servers),
            dns_ns_records,
            task_id,
        )
        if normalize_name(name_server) in dns_ns_records:
            return True
    return False


def _account_for(custom_domain: CustomDomain) -> Optional[Account]:
    """Return the account that owns the custom domain."""
    user_profile = getattr(custom_domain, "user_profile", None)
    return user_profile.account if user_profile else None


def _notify(custom_domain: CustomDomain, subject: str, body: str) -> None:
    """Email the result of the verification to the account that owns the custom domain."""
    account = _account_for(custom_domain)
    if account:
        AccountContact.send_email_to_account(account=account, subject=subject, body=body)
