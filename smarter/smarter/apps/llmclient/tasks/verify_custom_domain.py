"""
Celery tasks for verifying llmclient custom domains.

A custom domain is verified when it is delegated to Smarter and its TLS certificate is issued,
which takes two steps, checked in order:

1. **NS delegation**: the domain's public NS records include one of the name servers of its
   DNS zone, e.g. an AWS Route53 hosted zone, i.e. the customer has delegated the domain to Smarter.
2. **TLS certificate**: the domain's certificate, e.g. an AWS ACM certificate, is ``ISSUED``. The
   provider validates the certificate with a DNS record in the zone, so it can only be issued after step 1.
   A certificate is requested if the domain has none. It names the domain alone, with no
   wildcard, and is never served: it is the proof of delegation.

https itself is served by each LLMClient that uses the domain, on its own subdomain,
``<llmclient>.<domain>``, with its own Kubernetes-managed certificate. The LLMClient's
deployment handles that, not the custom domain's verification.

Main Tasks
----------

- verify_custom_domain(hosted_zone_id, sleep_interval=None, max_attempts=None):
    Checks the steps once. If a step is not complete, it records why in the custom domain's
    ``verification_message``, and schedules itself to check again, until ``max_attempts``.

The custom domain's ``verification_status`` is Verifying while it is checked, Verified, with
``verified_at``, once its certificate is issued, and Failed if it is still not verified after the last attempt.
A domain that is already Verified stays Verified while it is re-verified, until it fails.

Signals
-------

- pre_verify_custom_domain: Sent before custom domain verification begins.
- post_verify_custom_domain: Sent after custom domain verification is completed.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Usage
-----

Queue it with :func:`smarter.apps.llmclient.tasks.queue.queue_verify_custom_domain`, never with ``.delay()`` (issue #1098):

    queue_verify_custom_domain(hosted_zone_id, sleep_interval, max_attempts)

Raises
------

LLMClientTaskError
    If the DNS zone does not exist.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
"""

from typing import Optional

import dns.resolver

from smarter.apps.account.models import Account, AccountContact
from smarter.apps.infrastructure.const import CertificateStatus
from smarter.apps.infrastructure.exceptions import (
    CertificateNotFoundError,
    CertificateTimeoutError,
    DNSRecordTimeoutError,
)
from smarter.apps.infrastructure.services import infrastructure
from smarter.apps.infrastructure.services.dns import normalize_name
from smarter.apps.llmclient.models import LLMClient, LLMClientCustomDomain
from smarter.apps.llmclient.signals import (
    post_verify_custom_domain,
    pre_verify_custom_domain,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .exceptions import LLMClientTaskError
from .utils import is_taskable

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

CERTIFICATE_ISSUED = CertificateStatus.ISSUED

Status = LLMClientCustomDomain.VerificationStatusChoices


@app.task(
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
    Verify that the custom domain of a DNS zone is delegated to Smarter, and that its TLS certificate is issued.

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
    from smarter.apps.llmclient.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    task_id = task_id or verify_custom_domain.request.id
    if not hosted_zone_id:
        custom_domain = None
        if custom_domain_id is not None:
            custom_domain = LLMClientCustomDomain.objects.filter(pk=custom_domain_id).first()
        if custom_domain is None:
            logger.error("custom domain %s not found. task_id: %s", custom_domain_id, task_id)
            return False
        if not custom_domain.aws_hosted_zone_id:
            # nothing can be verified, and nothing will change, until the domain is registered.
            message = (
                f"{custom_domain.domain_name} has no DNS zone, because it is not registered. "
                "Run smarter deploy to register it."
            )
            logger.warning("%s task_id: %s", message, task_id)
            custom_domain.set_verification_status(Status.FAILED, message)
            return False
        hosted_zone_id = str(custom_domain.aws_hosted_zone_id)
    if not is_taskable():
        return False
    hours = 24
    sleep_interval = sleep_interval or 1800
    max_attempts = max_attempts or int(hours * (3600 / sleep_interval))

    zone = infrastructure.dns.get_zone_by_id(hosted_zone_id)
    if zone is None:
        raise LLMClientTaskError(f"DNS zone {hosted_zone_id} does not exist.")
    domain_name = zone.name
    custom_domain = LLMClientCustomDomain.objects.filter(aws_hosted_zone_id=hosted_zone_id).first()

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
        if custom_domain:
            custom_domain.set_verification_status(Status.VERIFIED)
            _deploy_llmclient_on(custom_domain)
            _notify(
                custom_domain,
                subject=f"Domain Verification for {domain_name} Successful",
                body=(
                    f"Your domain {domain_name} has been verified: its DNS is delegated to Smarter, and its "
                    "TLS certificate is issued.\n\n"
                    "Your custom domain is now active and ready to use with your LLMClients.\n"
                    f"If you have any questions, please contact {smarter_settings.platform_branding_support_email}."
                ),
            )
        else:
            logger.info("domain %s is not a LLMClient custom domain.", domain_name)
        post_verify_custom_domain.send(
            sender=verify_custom_domain,
            hosted_zone_id=hosted_zone_id,
            domain_name=domain_name,
            verified=True,
            task_id=task_id,
        )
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

    if custom_domain:
        custom_domain.set_verification_status(Status.FAILED, blocker)
        _notify(
            custom_domain,
            subject=f"Domain Verification Failure for {domain_name}",
            body=(
                f"We were unable to verify your domain {domain_name}: {blocker}\n\n"
                f"We made {max_attempts} attempts over a period of {hours} hours to verify the domain.\n"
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
    return False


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
    certificate_status = _certificate_status(domain_name)
    if certificate_status != CERTIFICATE_ISSUED:
        return f"The TLS certificate of {domain_name} is not issued yet. Its status is {certificate_status}."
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


def _certificate_status(domain_name: str) -> str:
    """
    Return the status of the domain's TLS certificate, e.g. PENDING_VALIDATION or ISSUED.

    If the domain has no certificate, one is requested. While it is pending validation, its DNS validation
    records are created, or found, on each check, with one look each (ADR-030, rule 2): a provider takes a few
    seconds to generate them, and the next check, which the task schedules, creates what is missing. Before,
    they were created only with the certificate, after a wait of up to ten minutes, and a certificate whose
    wait ran out never got them.
    """
    certificates = infrastructure.certificates
    certificate_id, _ = certificates.get_or_create_certificate(domain_name)
    status = certificates.certificate_status(certificate_id)
    if status != CertificateStatus.PENDING_VALIDATION:
        return status
    try:
        certificates.create_validation_records(certificate_id, max_attempts=1)
    except (CertificateNotFoundError, CertificateTimeoutError, DNSRecordTimeoutError) as e:
        logger.info("the validation records of %s are not ready yet: %s", domain_name, e)
    return status


def _deploy_llmclient_on(custom_domain: LLMClientCustomDomain) -> None:
    """Deploy the llmclient that uses the custom domain on its custom host, if it is deployed."""
    # pylint: disable=import-outside-toplevel
    from smarter.apps.llmclient.tasks import queue

    # LLMClient.custom_domain is one-to-one, so a domain belongs to at most one LLMClient. The queue function
    # decides whether it is served on the domain.
    llmclient = LLMClient.objects.filter(custom_domain=custom_domain).first()
    if llmclient:
        queue.queue_deploy_custom_api(llmclient)


def _account_for(custom_domain: LLMClientCustomDomain) -> Optional[Account]:
    """Return the account that owns the custom domain."""
    user_profile = getattr(custom_domain, "user_profile", None)
    return user_profile.account if user_profile else None


def _notify(custom_domain: LLMClientCustomDomain, subject: str, body: str) -> None:
    """Email the result of the verification to the account that owns the custom domain."""
    account = _account_for(custom_domain)
    if account:
        AccountContact.send_email_to_account(account=account, subject=subject, body=body)
