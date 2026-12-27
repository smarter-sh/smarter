"""
Verification: the Celery task that waits until a custom domain is delegated to Smarter and can issue certificates.

A registered domain cannot serve anything until its owner delegates it to the name servers of its DNS zone, which the
owner does at their registrar, and which may take a day to take effect. :func:`verify_custom_domain` checks the domain
periodically until it is ready, and records in the CustomDomain what is still missing, so that the owner knows what to
do.

**The steps of verification**

A domain is verified when both steps are complete. :func:`_verification_blocker` checks them in order:

1. **NS delegation**: the domain's public NS records include one of the name servers of its DNS zone, e.g. an AWS
   Route53 hosted zone.
2. **Certificate issuer**: the domain's cert-manager ClusterIssuer exists and is Ready
   (:mod:`smarter.apps.core.customdomain.cluster_issuer`). Every check creates or updates the issuer once step 1 is
   complete. The issuer answers its DNS-01 challenges in the domain's own zone, so it can issue certificates only
   after the delegation. The step is skipped if ``smarter_settings.app_customdomain_tasks_create_cluster_issuer`` is
   False.

**How it works**

For example, a customer registers ``example.com``, and delegates it an hour later:

1. The first check finds no delegation. The task sets ``verification_status`` to Verifying and
   ``verification_message`` to the NS records that the customer must add, and queues itself to run again in 30
   minutes, the default interval.
2. A later check finds the delegation, and creates the ClusterIssuer. If the issuer is not Ready yet, the task checks
   again after the same interval.
3. The next check finds both steps complete. :func:`_verified` sets the status to Verified, sends
   :data:`~smarter.apps.core.customdomain.signals.custom_domain_verified`, and emails the account.
4. Each LLMClient and Proxy that uses the domain is deployed on it, by the receiver of its own app.

If a step is still incomplete after the last check, :func:`_failed` sets the status to Failed and emails the reason. A
domain that is already Verified stays Verified while it is checked again, unless the last check fails.

**What verification does not cover**

Each resource that uses the domain has a host, an ingress and a certificate of its own, e.g. for
``support.example.com``. The deployment of the resource creates them.

**Signals**

- ``pre_verify_custom_domain``: sent before the first check.
- ``custom_domain_verified``: sent when the domain is verified, for the resources that serve on it.
- ``post_verify_custom_domain``: sent when verification ends, with its result.

**Rules**

- Always queue the task with :func:`~smarter.apps.core.customdomain.tasks.queue.queue_verify_custom_domain`, never
  with ``delay()`` (issue #1098). ``manage.py verify_custom_domain --foreground`` runs it synchronously.
- Celery retries the task after any exception, e.g. a
  :class:`~smarter.apps.core.customdomain.exceptions.CustomDomainTaskError` for a DNS zone that does not exist.
  ``smarter_settings`` determines the queue, the number of retries and the backoff.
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
    Check once whether a custom domain is verified, and queue another check if it is not.

    The task never sleeps, so it does not occupy a Celery worker while DNS changes propagate. Identify the domain with
    either ``hosted_zone_id`` or ``custom_domain_id``. A CustomDomain that has no DNS zone, because it was never
    registered with ``smarter deploy``, is marked Failed at once.

    :param hosted_zone_id: The id of the domain's DNS zone, e.g. an AWS Route53 hosted zone.
    :param sleep_interval: The interval between two checks, in seconds. The default is 1800, i.e. 30 minutes.
    :param max_attempts: The maximum number of checks. By default, as many as fit in 24 hours.
    :param attempt: The number of checks that were already made. The task increments it when it queues itself.
    :param task_id: The id of the first check's Celery task, for the log and the signals.
    :param custom_domain_id: The id of the CustomDomain, which is used only if ``hosted_zone_id`` is empty.
    :returns: True if the domain is verified. None if it will be checked again. False if it is not verified after the
        last check, cannot be verified, or the infrastructure services are unavailable.
    :raises CustomDomainTaskError: If the DNS zone does not exist.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

    task_id = task_id or verify_custom_domain.request.id
    if not hosted_zone_id:
        hosted_zone_id = _hosted_zone_id_of(custom_domain_id, task_id)
        if hosted_zone_id is None:
            return False
    if not is_taskable():
        return False
    hours = 24
    sleep_interval = sleep_interval or 1800
    # at least one check, also if the interval is longer than 24 hours.
    max_attempts = max_attempts or max(1, int(hours * (3600 / sleep_interval)))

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
        _attempts_text(max_attempts, sleep_interval),
        task_id,
    )
    return False


def _attempts_text(attempts: int, sleep_interval: int) -> str:
    """
    Describe the checks that were made, and the time between the first and the last, for the email.

    :param attempts: The number of checks.
    :param sleep_interval: The interval between two checks, in seconds.
    :returns: The description, e.g. ``48 attempts over a period of 23 hours and 30 minutes``.
    """
    if attempts == 1:
        return "1 attempt"
    total_minutes = round((attempts - 1) * sleep_interval / 60)
    hours, minutes = divmod(total_minutes, 60)
    parts = []
    if hours:
        parts.append("1 hour" if hours == 1 else f"{hours} hours")
    if minutes or not hours:
        parts.append("1 minute" if minutes == 1 else f"{minutes} minutes")
    duration = " and ".join(parts)
    return f"{attempts} attempts over a period of {duration}"


def _hosted_zone_id_of(custom_domain_id: Optional[int], task_id: Optional[str]) -> Optional[str]:
    """
    Return the id of a custom domain's DNS zone, for a caller that identifies the domain by its own id.

    A CustomDomain that has no DNS zone, because it is not registered, is marked Failed, with the reason.

    :param custom_domain_id: The id of the CustomDomain, or None.
    :param task_id: The id of the first check's task, for the log.
    :returns: The DNS zone's id, or None if the CustomDomain does not exist or has no zone.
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
    Mark a domain as verified, announce it with the app's signals, and email the account that owns it.

    A DNS zone that belongs to no CustomDomain is only logged, and announced with ``post_verify_custom_domain``.

    :param custom_domain: The CustomDomain of the DNS zone, or None if there is none.
    :param hosted_zone_id: The id of the DNS zone.
    :param domain_name: The domain.
    :param task_id: The id of the first check's task, for the signal.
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
    Mark a domain as failed after its last check, and email the reason to the account that owns it.

    :param custom_domain: The CustomDomain of the DNS zone, or None if there is none.
    :param hosted_zone_id: The id of the DNS zone.
    :param domain_name: The domain.
    :param blocker: The reason that the domain is not verified, which becomes its ``verification_message``.
    :param attempts: A description of the checks that were made, for the email, e.g. ``48 attempts over a period of 23
        hours and 30 minutes``.
    :param task_id: The id of the first check's task, for the signal.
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
    Check the steps of verification in order, and return the reason that the first incomplete one is incomplete.

    Once the domain is delegated, this also creates or updates its ClusterIssuer in the Kubernetes cluster.

    :param hosted_zone_id: The id of the domain's DNS zone.
    :param domain_name: The domain.
    :param task_id: The id of the first check's task, for the log.
    :returns: The reason, written for the domain's owner, or None if the domain is verified.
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
    """
    Return whether the domain's public NS records include one of its DNS zone's name servers.

    An error of the DNS query is logged, and counts as not delegated.

    :param hosted_zone_id: The id of the domain's DNS zone.
    :param domain_name: The domain, whose NS records are queried in public DNS.
    :param task_id: The id of the first check's task, for the log.
    :returns: True if the domain is delegated to its zone.
    """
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
    """
    Return the account that owns a custom domain.

    :param custom_domain: The CustomDomain.
    :returns: The account of the domain's owner, or None if the domain has no owner.
    """
    user_profile = getattr(custom_domain, "user_profile", None)
    return user_profile.account if user_profile else None


def _notify(custom_domain: CustomDomain, subject: str, body: str) -> None:
    """
    Email the result of a verification to the contacts of the account that owns the custom domain.

    :param custom_domain: The CustomDomain. If it has no account, no email is sent.
    :param subject: The subject of the email.
    :param body: The text of the email.
    """
    account = _account_for(custom_domain)
    if account:
        AccountContact.send_email_to_account(account=account, subject=subject, body=body)
