"""
Registration: the Celery task that creates a custom domain's DNS zone, and starts its verification.

Before Smarter can serve a resource on a customer's domain, the domain needs a DNS zone in the cloud provider, such as
an AWS Route53 hosted zone, which Smarter can write to. :func:`register_custom_domain` creates the zone and stores its
id in the CustomDomain. The customer then delegates the domain to the zone's name servers.

**How it works**

For example, a customer registers ``example.com``:

1. ``smarter apply`` creates the CustomDomain, and ``smarter deploy`` queues :func:`register_custom_domain`, with
   :func:`~smarter.apps.core.customdomain.tasks.queue.queue_register_custom_domain`.
2. :func:`already_registered` returns False, because the CustomDomain has no DNS zone yet.
3. The task checks that no other account has claimed the domain, creates the zone, and stores the zone's id.
4. The task marks the domain Verifying, and queues
   :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`, which waits for the
   customer to delegate the domain, and then creates its certificate issuer.

**Signals**

The task sends ``pre_register_custom_domain`` when it starts, and ``post_register_custom_domain`` when the domain is
registered, or already was.

**Rules**

- Always queue the task with ``queue_register_custom_domain()``, never with ``delay()`` (issue #1098). ``manage.py
  register_custom_domain`` runs it synchronously.
- A domain belongs to one account. The task raises
  :class:`~smarter.apps.core.customdomain.exceptions.CustomDomainExistsError` if another account has it.
- Celery retries the task after any exception. ``smarter_settings`` determines the queue, the number of retries and
  the backoff.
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
    Return whether the account's custom domain already has its DNS zone, and resume its verification if so.

    If the domain has a zone but is not verified, the function sets its status to Verifying, and queues its
    verification. It also sends ``post_register_custom_domain``. If the domain has no zone, the function changes
    nothing, and the caller proceeds with the registration.

    :param account: The account that registers the domain.
    :param account_id: The account's id, which the signal passes on.
    :param domain_name: The domain, as the DNS service resolved it.
    :param task_id: The task's id, for the log and the signal.
    :returns: True if the domain is already registered.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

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
    Register an account's custom domain: create its DNS zone, and queue its verification.

    The task finds the account's CustomDomain by its domain name, whichever user of the account owns it. If the
    account has none, the task creates one, owned by the account's administrator. Running the task again for a
    registered domain creates nothing: see :func:`already_registered`.

    A new DNS zone is a billable cloud resource.

    :param account_id: The id of the account that registers the domain.
    :param domain_name: The domain, e.g. ``example.com``.
    :returns: True if the domain is registered, or already was. False if the infrastructure services are unavailable,
        in which case nothing was done.
    :raises CustomDomainExistsError: If another account has already claimed the domain.
    :raises Account.DoesNotExist: If the account does not exist.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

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
