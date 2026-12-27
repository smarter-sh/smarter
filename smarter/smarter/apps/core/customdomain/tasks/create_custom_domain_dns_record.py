"""
DNS records: the Celery task that creates a record in a custom domain's DNS zone, and stores a copy of it.

Once an organization has delegated its domain to Smarter, Smarter answers for the domain in DNS, and a host on the
domain exists only if the domain's zone has a record for it. :func:`create_custom_domain_dns_record` writes one record
to the zone, such as a CNAME, and saves it as a :class:`~smarter.apps.core.customdomain.models.CustomDomainDNS` row.
The Custom Domain list and the domain's manifest show the rows, without a request to the cloud provider.

**How it works**

1. The task sends ``pre_create_custom_domain_dns_record``, and loads the CustomDomain.
2. It creates the record in the zone, or finds the existing one.
3. A new record can take a moment to appear in the zone. If it has not appeared, the task queues itself again, with
   :func:`~smarter.apps.core.customdomain.tasks.queue.queue_create_custom_domain_dns_record`, instead of sleeping
   (ADR-030, rule 2). It gives up after the DNS service's ``record_wait_attempts`` attempts.
4. It creates or updates the CustomDomainDNS row, and sends ``post_create_custom_domain_dns_record``.

**Rules**

- Registering or verifying a domain doesn't queue the task, and neither does deploying an LLMClient or a Proxy on it.
  Those apps create the records of their hosts themselves. Queue the task for any other record that a domain needs.
- Always queue the task with ``queue_create_custom_domain_dns_record()``, never with ``delay()`` (issue #1098).
- Celery retries the task after any exception. ``smarter_settings`` determines the queue, the number of retries and
  the backoff.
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
    Create a DNS record in a custom domain's zone, and save it as a CustomDomainDNS row.

    The task is idempotent: it finds an existing record, and corrects its value if it differs. It does nothing if the
    infrastructure services are unavailable. Each attempt sends ``pre_create_custom_domain_dns_record``, and the
    attempt that succeeds sends ``post_create_custom_domain_dns_record``.

    :param custom_domain_id: The id of the CustomDomain.
    :param record_name: The record's name, e.g. ``example.com.``.
    :param record_type: The record's type, e.g. ``A`` or ``CNAME``.
    :param record_value: The record's value, e.g. an IP address or the target of a CNAME.
    :param record_ttl: The record's TTL, in seconds.
    :param attempt: The number of this attempt, counting from 1. The task increments it when it queues itself again.
    :raises CustomDomainNotFoundError: If the CustomDomain does not exist.
    :raises DNSRecordTimeoutError: If the record has not appeared in the zone by the last attempt.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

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
