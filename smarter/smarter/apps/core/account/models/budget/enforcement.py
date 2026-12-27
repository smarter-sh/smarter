"""
Enforcement: the check before each charge, and the evaluations that create and remove the locks that it looks for.

A budget is enforced in two steps, so that a prompt never waits for a sum of charges:

1. **Before spending**, a feature such as the harness or a Proxy calls :func:`charge_authorization`. It looks for a
   lock, with :func:`get_resource_lock_message`, and raises
   :class:`~smarter.apps.core.account.models.budget.SmarterBudgetExceededError` if it finds one.
2. **After spending**, the signal of the new charge calls :func:`evaluate_resource_constraints`, which compares the
   resource's spending to its budgets. Celery Beat also calls :func:`evaluate_budgets` every hour, which unlocks the
   resources whose billing period has ended.
"""

from datetime import datetime
from typing import Optional, Union

from cache_results import cache_results
from django.db.models import Q
from django.utils import timezone

from smarter.apps.core.account.signals import (
    budget_released,
    charge_authorized,
    charge_declined,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .constraint import ResourceConstraint
from .errors import SmarterBudgetExceededError
from .lock import ResourceLock

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

LOCK_CACHE_TIMEOUT = 60  # seconds. Locks also invalidate it when they are created or removed.


@cache_results(timeout=LOCK_CACHE_TIMEOUT)
def get_resource_lock_message(resource_locator: str) -> Optional[str]:
    """
    Return the message of the lock that forbids charges to a resource, or None if there is none.

    It is cached for a minute, because it is read before every charge. Saving or deleting a lock clears it at once. A
    lock that merely expires can keep refusing charges until the minute has passed.

    :param resource_locator: The resource's record locator.
    :returns: The message of an unexpired lock of an active constraint, or None.
    """
    lock = (
        ResourceLock.objects.filter(resource_locator=resource_locator, resource_constraint__is_active=True)
        .filter(Q(expiration_date__isnull=True) | Q(expiration_date__gt=timezone.now()))
        .select_related("resource_constraint__budget")
        .first()
    )
    return lock.message if lock else None


def charge_authorization(resource_locator: Union[list[str], str], on_behalf_of: Optional[str] = None) -> bool:
    """
    Check that no budget forbids charges to the resources that a request is about to spend on.

    Call it before anything that costs money, such as a call to an LLM. The harness, the Proxies, vector searches and
    transcriptions do. It checks for locks, and doesn't add up any spending, so it is cheap.

    **Example**::

        charge_authorization([llmclient.record_locator, user_profile.record_locator], "MyHarness")

    **Signals:** ``charge_authorized`` for each resource that may be charged, and ``charge_declined`` for the first that
    may not.

    :param resource_locator: The record locator of the resource, or a list of them. Empty ones are skipped.
    :param on_behalf_of: The name of the code or the kind of charge that asks, which only the signals receive.
    :returns: True. It never returns False.
    :raises SmarterBudgetExceededError: If a lock forbids charges to one of the resources.
    """
    if isinstance(resource_locator, str):
        resource_locator = [resource_locator]

    for resource in resource_locator:
        if not resource:
            continue
        message = get_resource_lock_message(resource)
        if message:
            charge_declined.send(sender=charge_authorization, record_locator=resource, charge=on_behalf_of)
            raise SmarterBudgetExceededError(message, resource_locator=resource)
        charge_authorized.send(sender=charge_authorization, record_locator=resource, charge=on_behalf_of)
    return True


def evaluate_resource_constraints(resource_locator: str, now: Optional[datetime] = None) -> list["ResourceLock"]:
    """
    Evaluate every active budget that is attached to a resource.

    It is called after each new charge to the resource. An error in one evaluation is logged, and the others continue.

    :param resource_locator: The resource's record locator.
    :param now: The time of the evaluation. Defaults to now.
    :returns: The resource's locks.
    """
    retval = []
    for constraint in ResourceConstraint.objects.filter(
        resource_locator=resource_locator, is_active=True
    ).select_related("budget"):
        try:
            lock = constraint.evaluate(now)
            if lock:
                retval.append(lock)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("failed for %s: %s", constraint, e)
    return retval


def evaluate_budgets(now: Optional[datetime] = None) -> int:
    """
    Delete the locks that no longer apply, and evaluate every active budget of every resource.

    Celery Beat runs it hourly, with the task ``evaluate_budget_constraints``, so that resources are unlocked at the end
    of a billing period even when nobody uses them. An error in one evaluation is logged, and the others continue.

    :param now: The time of the evaluation. Defaults to now.
    :returns: The number of resource constraints that are locked.
    """
    now = now or timezone.now()
    for lock in ResourceLock.objects.filter(Q(expiration_date__lte=now) | Q(resource_constraint__is_active=False)):
        budget_released.send(sender=ResourceConstraint, resource_constraint=lock.resource_constraint)
        lock.delete()
    retval = 0
    for constraint in ResourceConstraint.objects.filter(is_active=True).select_related("budget"):
        try:
            if constraint.evaluate(now):
                retval += 1
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error("failed for %s: %s", constraint, e)
    return retval


__all__ = [
    "charge_authorization",
    "evaluate_budgets",
    "evaluate_resource_constraints",
    "get_resource_lock_message",
]
