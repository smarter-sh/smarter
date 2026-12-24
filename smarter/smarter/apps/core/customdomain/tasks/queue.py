"""
The one place that queues the customdomain app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else: not by the custom-domain broker, the management commands or other apps,
and not by the tasks themselves when one continues another, or checks again later (issue #1098). So this module is
where to look for what queues a task, and the one place that a test patches so that nothing reaches a real worker,
which holds real credentials.

Each function queues its task once the current transaction commits, so that a task never runs before the row it
reads is committed, and a request that rolls back queues nothing. Outside a transaction, e.g. in a management
command or in a worker, the task is queued at once. A function whose task checks again later takes a
``countdown``, the seconds to wait before it runs.

The task modules import this module inside the function that queues, because this module imports each of them.
"""

from typing import Optional

from django.db import transaction

from .create_custom_domain_dns_record import create_custom_domain_dns_record
from .delete_cluster_issuer import delete_cluster_issuer
from .register_custom_domain import register_custom_domain
from .verify_custom_domain import verify_custom_domain


def queue_register_custom_domain(account_id: int, domain_name: str) -> None:
    """
    Queue :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain`,.

    which registers a custom domain in the cloud's DNS.

    The custom-domain broker's ``deploy`` calls it.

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
    Queue :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain`, which checks a custom domain's NS records.

    :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` calls it once the domain
    is registered, ``manage.py verify_custom_domain`` calls it, and the task, to check again later.

    :param hosted_zone_id: The id of the domain's hosted zone.
    :param sleep_interval: Seconds between two checks, or None for the task's default.
    :param max_attempts: How many checks before it gives up, or None for the task's default.
    :param attempt: How many checks came before.
    :param task_id: The id of the first check's task, for the log.
    :param countdown: Seconds to wait before it runs, or 0 to run as soon as a worker is free.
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
    Queue :func:`~smarter.apps.core.customdomain.tasks.create_custom_domain_dns_record.create_custom_domain_dns_record`, to wait for a record again.

    The task calls it while the cloud's DNS hasn't confirmed the record yet.

    :param custom_domain_id: The id of the custom domain whose zone holds the record.
    :param record_name: The record's name.
    :param record_type: The record's type, e.g. ``CNAME``.
    :param record_value: The record's value.
    :param record_ttl: The record's TTL, in seconds.
    :param attempt: Which try this is.
    :param countdown: Seconds to wait before it runs.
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
    Queue :func:`~smarter.apps.core.customdomain.tasks.delete_cluster_issuer.delete_cluster_issuer`, which deletes a custom domain's ClusterIssuer.

    The receiver of a custom domain's deletion calls it.

    :param domain_name: The custom domain that was deleted, e.g. ``example.com``.
    """
    kwargs = {"domain_name": domain_name}
    transaction.on_commit(lambda: delete_cluster_issuer.apply_async(kwargs=kwargs))


__all__ = [
    "queue_create_custom_domain_dns_record",
    "queue_delete_cluster_issuer",
    "queue_register_custom_domain",
    "queue_verify_custom_domain",
]
