"""
Queueing: the functions through which all other code starts the customdomain app's Celery tasks.

Each task has a ``queue_*`` function in this module. The manifest broker, the signal receivers, the management
commands and the tasks themselves all call that function, and never the task's own ``delay()`` or ``apply_async()``
(issue #1098). The module is therefore the one place that shows what starts a task, and the one place that a test must
patch to prevent a task from reaching a real worker, which holds real cloud credentials.

**Rules**

- **A task is queued when the current transaction commits.** A task never runs before the row that it reads is
  committed, and a request that is rolled back queues nothing. Outside a transaction, as in a management command or a
  worker, the task is queued immediately.
- **A task that must wait queues itself again.** It passes a ``countdown``, in seconds, instead of sleeping, so it
  does not occupy a worker while DNS changes propagate.

This module imports the module of every task. A task module must therefore import this one inside the function that
queues, to avoid a circular import.
"""

from typing import Optional

from django.db import transaction

from .create_custom_domain_dns_record import create_custom_domain_dns_record
from .delete_cluster_issuer import delete_cluster_issuer
from .register_custom_domain import register_custom_domain
from .verify_custom_domain import verify_custom_domain


def queue_register_custom_domain(account_id: int, domain_name: str) -> None:
    """
    Queue ``register_custom_domain``, which registers a custom domain in the cloud provider's DNS.

    The ``deploy`` command of the custom domain broker calls it. See
    :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain`.

    :param account_id: The id of the account that owns the domain.
    :param domain_name: The domain, e.g. ``example.com``.
    """
    kwargs = {"account_id": account_id, "domain_name": domain_name}
    transaction.on_commit(lambda: register_custom_domain.apply_async(kwargs=kwargs))


def queue_verify_custom_domain(
    hosted_zone_id: Optional[str],
    sleep_interval: Optional[int] = None,
    max_attempts: Optional[int] = None,
    attempt: int = 0,
    task_id: Optional[str] = None,
    countdown: float = 0,
) -> None:
    """
    Queue ``verify_custom_domain``, which checks whether a custom domain is delegated to Smarter.

    Three callers use it: :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain`,
    after it registers the domain; ``manage.py verify_custom_domain``; and the task itself, to check again later. See
    :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`.

    :param hosted_zone_id: The id of the domain's DNS zone.
    :param sleep_interval: The interval between two checks, in seconds, or None for the task's default.
    :param max_attempts: The maximum number of checks, or None for the task's default.
    :param attempt: The number of checks that were already made.
    :param task_id: The id of the first check's Celery task, which identifies all of the checks in the log.
    :param countdown: The delay before the task runs, in seconds. With 0, it runs as soon as a worker is free.
    """
    kwargs = {
        "hosted_zone_id": hosted_zone_id,
        "sleep_interval": sleep_interval,
        "max_attempts": max_attempts,
        "attempt": attempt,
        "task_id": task_id,
    }
    transaction.on_commit(lambda: verify_custom_domain.apply_async(kwargs=kwargs, countdown=countdown))


def queue_create_custom_domain_dns_record(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    custom_domain_id: int,
    record_name: str,
    record_type: str,
    record_value: str,
    record_ttl: int,
    attempt: int,
    countdown: float,
) -> None:
    """
    Queue ``create_custom_domain_dns_record`` again, to wait for a new DNS record to appear in its zone.

    The task calls it until the cloud provider's DNS confirms the record. See
    :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record`.

    :param custom_domain_id: The id of the custom domain whose zone contains the record.
    :param record_name: The record's name.
    :param record_type: The record's type, e.g. ``CNAME``.
    :param record_value: The record's value.
    :param record_ttl: The record's TTL, in seconds.
    :param attempt: The number of this attempt, counting from 1.
    :param countdown: The delay before the task runs, in seconds.
    """
    kwargs = {
        "custom_domain_id": custom_domain_id,
        "record_name": record_name,
        "record_type": record_type,
        "record_value": record_value,
        "record_ttl": record_ttl,
        "attempt": attempt,
    }
    transaction.on_commit(lambda: create_custom_domain_dns_record.apply_async(kwargs=kwargs, countdown=countdown))


def queue_delete_cluster_issuer(domain_name: str) -> None:
    """
    Queue ``delete_cluster_issuer``, which deletes a custom domain's ClusterIssuer from the cluster.

    The ``post_delete`` receiver of CustomDomain calls it. See
    :func:`~smarter.apps.core.customdomain.tasks.delete_cluster_issuer.delete_cluster_issuer`.

    :param domain_name: The name of the deleted custom domain, e.g. ``example.com``.
    """
    kwargs = {"domain_name": domain_name}
    transaction.on_commit(lambda: delete_cluster_issuer.apply_async(kwargs=kwargs))


__all__ = [
    "queue_create_custom_domain_dns_record",
    "queue_delete_cluster_issuer",
    "queue_register_custom_domain",
    "queue_verify_custom_domain",
]
