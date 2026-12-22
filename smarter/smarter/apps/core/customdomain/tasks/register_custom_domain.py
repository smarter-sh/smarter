"""
Celery tasks for registering custom domains.

This module defines the Celery task that registers a custom domain: it creates the domain's DNS zone in the cloud
provider, and associates it with the account. The customer then delegates the domain to the zone's name servers,
and :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` checks the delegation, and
creates the domain's certificate issuer.

Main Tasks
----------

- register_custom_domain(account_id, domain_name):
    Registers a customer's custom domain name in the cloud provider's DNS and associates its zone with the account.

Signals
-------

- pre_register_custom_domain: Sent before custom domain registration begins.
- post_register_custom_domain: Sent after custom domain registration is completed.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Logging
-------

Task execution and domain registration are logged using the smarter logging library, with waffle switches for task and custom domain logging.

Usage
-----

Queue it with :func:`smarter.apps.core.customdomain.tasks.queue.queue_register_custom_domain`, never with ``.delay()`` (issue #1098):

    queue_register_custom_domain(account_id, domain_name)

Raises
------

CustomDomainExistsError
    If the domain is already registered to another account.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
"""

from typing import Optional

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.customdomain.exceptions import CustomDomainExistsError
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import (
    post_register_custom_domain,
    pre_register_custom_domain,
)
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING]
)


def already_registered(account: Account, account_id: int, domain_name: str, task_id: Optional[str]) -> bool:
    """
    Whether the account's custom domain exists, and has its DNS zone, so there is nothing to register.

    If so, its verification is queued, unless it is verified, and post_register_custom_domain is sent. If not, the
    registration proceeds.

    :param account: The account.
    :param account_id: Its id, for the signal.
    :param domain_name: The resolved domain name.
    :param task_id: The task's id, for logging and the signal.
    :returns: True if the domain is already registered.
    """
    from smarter.apps.core.customdomain.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    existing = CustomDomain.objects.filter(user_profile__account=account, domain_name=domain_name).first()
    if existing is None or not existing.aws_hosted_zone_id:
        logger.info(
            "custom domain %s of account %s has no DNS zone yet. Proceeding to create it. task_id: %s",
            domain_name,
            account.company_name,
            task_id,
        )
        return False
    # we found the custom domain and its zone. verify it, unless it is verified.
    if not existing.is_verified:
        existing.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFYING, "Verification has started.")
        queue.queue_verify_custom_domain(existing.aws_hosted_zone_id)
    post_register_custom_domain.send(
        sender=register_custom_domain,
        account_id=account_id,
        domain_name=domain_name,
        outcome=f"it already exists for account {account.company_name}, with its DNS zone. Nothing to do",
        task_id=task_id,
    )
    return True


@app.task(
    name=f"{TASK_NAME_PREFIX}.register_custom_domain.register_custom_domain",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def register_custom_domain(account_id: int, domain_name: str) -> bool:
    """
    Register a customer's custom domain name in the cloud provider's DNS and associate its zone with the account.

    This Celery task performs the following steps:
    1. Sends a pre-register signal for the custom domain.
    2. Checks if the custom domain and its DNS zone already exist.
    3. Ensures the domain is not registered by another account.
    4. Creates a DNS zone for the custom domain if needed.
    5. Associates the DNS zone with the account.
    6. Queues the domain's verification, which waits for the customer to delegate it to the zone.
    7. Sends a post-register signal for the custom domain.

    Parameters
    ----------
    account_id : int
        The primary key of the Account for which the custom domain is being registered.
    domain_name : str
        The custom domain name to register.

    Signals
    -------
    pre_register_custom_domain : django.dispatch.Signal
        Sent before the custom domain registration begins.
    post_register_custom_domain : django.dispatch.Signal
        Sent after the custom domain registration is completed.

    Returns
    -------
    bool
        True if the domain is registered, or already was, and False if the infrastructure
        services are not available, so nothing was done.

    Raises
    ------
    CustomDomainExistsError
        If the domain is already registered to another account.
    Exception
        Any exception raised during the registration process will trigger a retry according to Celery settings.
    """
    from smarter.apps.core.customdomain.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    if not is_taskable():
        return False

    task_id = register_custom_domain.request.id
    pre_register_custom_domain.send(
        sender=register_custom_domain, account_id=account_id, domain_name=domain_name, task_id=task_id
    )
    account = Account.objects.get(id=account_id)
    admin = get_cached_admin_user_for_account(account=account)
    admin_user_profile = UserProfile.get_cached_object(user=admin, account=account)  # type: ignore[assignment]
    domain_name = infrastructure.dns.resolve_domain(domain_name)

    logger.info(
        "Account %s %s attempting to register custom domain %s task_id: %s",
        account.company_name,
        account.account_number,
        domain_name,
        task_id,
    )
    if already_registered(account, account_id, domain_name, task_id):
        return True

    # verify that no other account has registered the domain. The account's own CustomDomain,
    # e.g. from smarter apply, is the one that this task registers.
    domain_record = CustomDomain.objects.filter(domain_name=domain_name).exclude(user_profile__account=account).first()
    if domain_record is not None:
        err = f"Account {account.company_name} attempted to register {domain_name} but it is already registered to {domain_record.user_profile.account.company_name} task_id: {task_id}"
        logger.error(err)
        raise CustomDomainExistsError(err)
    logger.info(
        "domain %s is available to register. task_id: %s",
        domain_name,
        task_id,
    )

    # create a DNS zone for the custom domain
    zone, _ = infrastructure.dns.get_or_create_zone(domain_name)
    # the account's CustomDomain resource, e.g. from smarter apply, whoever in the account owns it.
    host = CustomDomain.objects.filter(user_profile__account=account, domain_name=domain_name).first()
    if host is None:
        host = CustomDomain.objects.create(user_profile=admin_user_profile, domain_name=domain_name)
    host.aws_hosted_zone_id = zone.id
    host.save()

    # the customer delegates the domain to the zone's name servers, which may take a day, so
    # verify_custom_domain checks again later until the delegation works.
    host.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFYING, "Verification has started.")
    queue.queue_verify_custom_domain(host.aws_hosted_zone_id)
    post_register_custom_domain.send(
        sender=register_custom_domain, account_id=account_id, domain_name=domain_name, task_id=task_id
    )
    return True
