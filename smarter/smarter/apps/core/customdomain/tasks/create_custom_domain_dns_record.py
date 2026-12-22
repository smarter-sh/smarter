"""
Celery tasks for custom domain DNS record management.

This module defines Celery tasks for creating and managing DNS records for custom domains in the cloud provider's DNS.

Main Tasks
----------

- create_custom_domain_dns_record(custom_domain_id, record_name, record_type, record_value, record_ttl=600):
    Gets or creates a DNS record in the DNS zone of a custom domain. Handles pre- and post-create signals, logging, and error retries.

Signals
-------

- pre_create_custom_domain_dns_record: Sent before a DNS record is created in the database.
- post_create_custom_domain_dns_record: Sent after a DNS record is created in the database.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Logging
-------

Task execution and DNS record creation are logged using the smarter logging library, with waffle switches for task and custom domain logging.

Usage
-----

Queue it with :func:`smarter.apps.core.customdomain.tasks.queue.queue_create_custom_domain_dns_record`, never with ``.delay()`` (issue #1098):

    queue_create_custom_domain_dns_record(custom_domain_id, record_name, record_type, record_value, record_ttl, attempt, countdown)

Raises
------

CustomDomainNotFoundError
    If the CustomDomain with the given ID does not exist.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
"""

from smarter.apps.core.customdomain.const import TASK_NAME_PREFIX
from smarter.apps.core.customdomain.exceptions import CustomDomainNotFoundError
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.apps.core.customdomain.signals import (
    post_create_custom_domain_dns_record,
    pre_create_custom_domain_dns_record,
)
from smarter.apps.core.infrastructure.exceptions import DNSRecordTimeoutError
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_custom_domain_dns_record.create_custom_domain_dns_record",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def create_custom_domain_dns_record(
    custom_domain_id: int,
    record_name: str,
    record_type: str,
    record_value: str,
    record_ttl: int = 600,
    attempt: int = 1,
) -> None:
    """
    Get or create a DNS record in the DNS zone of a custom domain.

    This Celery task performs the following steps:

    1. Sends a pre-create signal for the DNS record.
    2. Logs the DNS record creation request.
    3. Retrieves the CustomDomain instance by ID.
    4. Gets or creates the DNS record in the custom domain's DNS zone.
    5. Updates or creates the CustomDomainDNS record in the database.
    6. Sends a post-create signal for the DNS record.

    Parameters
    ----------
    custom_domain_id : int
        The primary key of the CustomDomain instance.
    record_name : str
        The DNS record name (e.g., 'example.com.').
    record_type : str
        The DNS record type (e.g., 'A', 'CNAME').
    record_value : str
        The value for the DNS record (e.g., IP address or CNAME target).
    record_ttl : int, optional
        The TTL (time to live) for the DNS record, in seconds. Default is 600.
    attempt : int, optional
        The number of this run. A new record can take a moment to appear in its zone: rather than sleep
        (ADR-030, rule 2), the task looks once, and queues itself again, up to the DNS service's
        ``record_wait_attempts`` runs.

    Returns
    -------
    None

    Signals
    -------
    pre_create_custom_domain_dns_record : django.dispatch.Signal
        Sent before the DNS record is created in the database.
    post_create_custom_domain_dns_record : django.dispatch.Signal
        Sent after the DNS record is created in the database.

    Raises
    ------
    CustomDomainNotFoundError
        If the CustomDomain with the given ID does not exist.
    Exception
        Any exception raised during the creation process will trigger a retry according to Celery settings.
    """
    from smarter.apps.core.customdomain.tasks import (
        queue,  # pylint: disable=import-outside-toplevel
    )

    if not is_taskable():
        return

    task_id = create_custom_domain_dns_record.request.id

    pre_create_custom_domain_dns_record.send(
        sender=create_custom_domain_dns_record,
        custom_domain_id=custom_domain_id,
        record_name=record_name,
        record_type=record_type,
        record_value=record_value,
        record_ttl=record_ttl,
        task_id=task_id,
    )
    try:
        custom_domain = CustomDomain.objects.get(id=custom_domain_id)
    except CustomDomain.DoesNotExist as e:
        err = f"CustomDomain {custom_domain_id} not found. task_id: {task_id}"
        logger.error(err)
        raise CustomDomainNotFoundError(err) from e

    try:
        record, _ = infrastructure.dns.get_or_create_record(
            zone_id=custom_domain.aws_hosted_zone_id,
            name=record_name,
            record_type=record_type,
            ttl=record_ttl,
            values=[record_value],
            max_attempts=1,
        )
    except DNSRecordTimeoutError as e:
        if attempt >= infrastructure.dns.record_wait_attempts:
            raise
        countdown = infrastructure.dns.record_wait_seconds
        logger.info("%s Checking again in %s seconds, attempt %s. task_id: %s", e, countdown, attempt + 1, task_id)
        queue.queue_create_custom_domain_dns_record(
            custom_domain_id,
            record_name,
            record_type,
            record_value,
            record_ttl,
            attempt=attempt + 1,
            countdown=countdown,
        )
        return
    try:
        # note: we cannot use the get_or_create method here because
        # of validation errors that are raised if record_value is
        # not present.
        dns_record = CustomDomainDNS.objects.get(
            custom_domain=custom_domain,
            record_name=record.name,
            record_type=record.type,
        )
        dns_record.record_value = ",".join(record.values)
        dns_record.record_ttl = record.ttl or record_ttl
        dns_record.save()
    except CustomDomainDNS.DoesNotExist:
        dns_record = CustomDomainDNS(
            custom_domain=custom_domain,
            record_name=record.name,
            record_type=record.type,
            record_value=",".join(record.values),
            record_ttl=record.ttl or record_ttl,
        )
        dns_record.save()

    post_create_custom_domain_dns_record.send(
        sender=create_custom_domain_dns_record,
        custom_domain_id=custom_domain_id,
        record_name=record_name,
        record_type=record_type,
        record_value=record_value,
        record_ttl=record_ttl,
        task_id=task_id,
    )
