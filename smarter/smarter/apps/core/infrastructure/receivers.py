"""
The audit log and the ledger: how Smarter records every change to its infrastructure.

The infrastructure services send a signal for each event, such as the creation of a DNS zone. ``receivers.py`` has one
receiver for each signal in :mod:`~smarter.apps.core.infrastructure.signals`. Every receiver writes a log entry, and the
receivers of the created and destroyed signals also write the ledger,
:class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`.

**How to read the log**

Each message begins with the provider and the service, in brackets. For example, the creation of a zone logs:

.. code-block:: text

    [aws.dns] creating billable dns.zone example.com
    [aws.dns] created billable dns.zone example.com (****MPLE8V)

A change to a billable resource is logged as a warning, because it changes what the platform costs. A failure is logged
as an error, and everything else as information. A resource that the inventory discovered is also logged as information,
because the platform did not create it.

**Rules**

- **The ledger never breaks an operation.** If a row cannot be written, :func:`_record` logs the error. The cloud
  resource already exists by then, and must not be reported as failed.
- **The log contains no identifying values.** Cloud account ids, resource ids and the recipients of emails are masked,
  because job logs are emailed, and Smarter's log is shown to users in the web console in DEBUG mode. The ledger keeps
  the complete resource ids.

The module also connects :func:`worker_starting_receiver`, which runs the startup checks of a Celery worker.
"""

# pylint: disable=W0613

from typing import Optional

from django.dispatch import receiver

from smarter.common.utils import mask_identifier
from smarter.lib import logging
from smarter.lib.celery_conf import worker_starting
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import InfrastructureResource
from .services.email import masked_recipients
from .signals import (
    billable_resource_created,
    billable_resource_creating,
    billable_resource_destroyed,
    billable_resource_destroying,
    email_failed,
    email_sent,
    infrastructure_authenticated,
    infrastructure_authentication_failed,
    infrastructure_connected,
    infrastructure_connection_failed,
    infrastructure_operation_failed,
    resource_applied,
    resource_created,
    resource_destroyed,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])


# pylint: disable=too-many-arguments
def _record(created: bool, service, provider, resource_type, resource_name, resource_id, billable: bool) -> None:
    """
    Record the creation or destruction of a resource in the ledger.

    An error is logged rather than raised, because the operation on the resource has already succeeded.

    :param created: True to record a creation, or False to record a destruction.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The provider's id of the resource, or None if it has none.
    :param billable: Whether the provider bills for the resource.
    """
    record = InfrastructureResource.record_created if created else InfrastructureResource.record_destroyed
    try:
        record(
            provider=str(provider),
            service=str(service),
            resource_type=str(resource_type),
            resource_name=str(resource_name),
            resource_id=str(resource_id) if resource_id else None,
            billable=billable,
        )
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("[%s.%s] could not record %s %s: %s", provider, service, resource_type, resource_name, e)


@receiver(infrastructure_authenticated, dispatch_uid="infrastructure_authenticated")
def handle_infrastructure_authenticated(sender, service, provider, identity=None, **kwargs):
    """
    Log that a provider authenticated with its cloud.

    Only the last four characters of the cloud account's id are logged. The id is not a secret, but job logs are emailed
    and sent to other systems, and four characters are enough to distinguish accounts.

    :param sender: The provider's class.
    :param service: The service's name, ``provider``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param identity: The identity that the provider authenticated as. Its ``Account`` or ``account`` is the account's
        id.
    :param kwargs: The signal's other arguments, which are ignored.
    """
    identity = identity or {}
    account = identity.get("Account")
    if not account:
        account = identity.get("account")
    logger.info("[%s.%s] authenticated, account %s", provider, service, _mask_account(account))


def _mask_account(account) -> Optional[str]:
    """
    Mask a cloud account's id, except for its last four characters.

    :param account: The account's id, e.g. an AWS account number, or None.
    :returns: The masked id, e.g. ``********3456``. An id of four characters or fewer is masked completely.
        None if there is no id.
    """
    if not account:
        return None
    account = str(account)
    if len(account) <= 4:
        return "*" * len(account)
    return "*" * (len(account) - 4) + account[-4:]


def _masked_resource_id(resource_id) -> Optional[str]:
    """
    Mask a resource's cloud id for the log, except for its last characters.

    The ledger keeps the complete id. The log identifies the resource by its type and name, and some ids reveal details
    of the infrastructure, e.g. the hostname of a load balancer, or the id of an EC2 instance or an EBS volume.
    Smarter's log is shown to users in the web console in DEBUG mode (#1168).

    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :returns: The masked id, e.g. ``****325c05``, or None if there is no id.
    """
    if not resource_id:
        return None
    masked_id = mask_identifier(str(resource_id))
    return masked_id


@receiver(infrastructure_authentication_failed, dispatch_uid="infrastructure_authentication_failed")
def handle_infrastructure_authentication_failed(sender, service, provider, error=None, **kwargs):
    """
    Log that a provider could not authenticate with its cloud.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param error: Why it failed.
    :param kwargs: The signal's other arguments.
    """
    logger.error("[%s.%s] authentication failed: %s", provider, service, error)


@receiver(infrastructure_connected, dispatch_uid="infrastructure_connected")
def handle_infrastructure_connected(sender, service, provider, **kwargs):
    """
    Log that a service connected to its backend.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param kwargs: The signal's other arguments.
    """
    logger.info("[%s.%s] connected", provider, service)


@receiver(infrastructure_connection_failed, dispatch_uid="infrastructure_connection_failed")
def handle_infrastructure_connection_failed(sender, service, provider, error=None, **kwargs):
    """
    Log that a service could not connect to its backend.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param error: Why it failed.
    :param kwargs: The signal's other arguments.
    """
    logger.error("[%s.%s] connection failed: %s", provider, service, error)


@receiver(billable_resource_creating, dispatch_uid="infrastructure_billable_resource_creating")
def handle_billable_resource_creating(sender, service, provider, resource_type, resource_name, **kwargs):
    """
    Log that a billable resource is about to be created.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param kwargs: The signal's other arguments.
    """
    logger.warning(
        "[%s.%s] creating billable %s %s",
        provider,
        service,
        resource_type,
        resource_name,
    )


@receiver(billable_resource_created, dispatch_uid="infrastructure_billable_resource_created")
def handle_billable_resource_created(
    sender, service, provider, resource_type, resource_name, resource_id=None, **kwargs
):
    """
    Log that a billable resource was created, and record it in the ledger.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :param kwargs: The signal's other arguments. ``reconciled`` is True when the inventory found the resource, or
        found it gone, rather than a service creating or destroying it.
    """
    if kwargs.get("reconciled"):
        # the inventory found it, or found it gone: no service created it.
        logger.info(
            "[%s.%s] found billable %s %s (%s), which already exists, and recorded it in the ledger",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    else:
        logger.warning(
            "[%s.%s] created billable %s %s (%s)",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    _record(True, service, provider, resource_type, resource_name, resource_id, billable=True)


@receiver(billable_resource_destroying, dispatch_uid="infrastructure_billable_resource_destroying")
def handle_billable_resource_destroying(
    sender, service, provider, resource_type, resource_name, resource_id=None, **kwargs
):
    """
    Log that a billable resource is about to be destroyed.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :param kwargs: The signal's other arguments.
    """
    logger.warning(
        "[%s.%s] destroying billable %s %s (%s)",
        provider,
        service,
        resource_type,
        resource_name,
        _masked_resource_id(resource_id),
    )


@receiver(billable_resource_destroyed, dispatch_uid="infrastructure_billable_resource_destroyed")
def handle_billable_resource_destroyed(
    sender, service, provider, resource_type, resource_name, resource_id=None, **kwargs
):
    """
    Log that a billable resource was destroyed, and record it in the ledger.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :param kwargs: The signal's other arguments. ``reconciled`` is True when the inventory found the resource, or
        found it gone, rather than a service creating or destroying it.
    """
    if kwargs.get("reconciled"):
        # the inventory found it, or found it gone: no service destroyed it.
        logger.info(
            "[%s.%s] found that billable %s %s (%s) no longer exists, and recorded it in the ledger",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    else:
        logger.warning(
            "[%s.%s] destroyed billable %s %s (%s)",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    _record(False, service, provider, resource_type, resource_name, resource_id, billable=True)


@receiver(resource_created, dispatch_uid="infrastructure_resource_created")
def handle_resource_created(sender, service, provider, resource_type, resource_name, resource_id=None, **kwargs):
    """
    Log that a resource was created or updated, and record it in the ledger.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :param kwargs: The signal's other arguments. ``reconciled`` is True when the inventory found the resource, or
        found it gone, rather than a service creating or destroying it.
    """
    if kwargs.get("reconciled"):
        # the inventory found it, or found it gone: no service created it.
        logger.info(
            "[%s.%s] found %s %s (%s), which already exists, and recorded it in the ledger",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    else:
        logger.info(
            "[%s.%s] created %s %s (%s)",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    _record(True, service, provider, resource_type, resource_name, resource_id, billable=False)


@receiver(resource_destroyed, dispatch_uid="infrastructure_resource_destroyed")
def handle_resource_destroyed(sender, service, provider, resource_type, resource_name, resource_id=None, **kwargs):
    """
    Log that a resource was destroyed, and record it in the ledger.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param resource_type: The resource's type, e.g. ``dns.zone``.
    :param resource_name: The resource's name, e.g. ``example.com``.
    :param resource_id: The resource's cloud id, or None if the provider has not assigned one.
    :param kwargs: The signal's other arguments. ``reconciled`` is True when the inventory found the resource, or
        found it gone, rather than a service creating or destroying it.
    """
    if kwargs.get("reconciled"):
        # the inventory found it, or found it gone: no service destroyed it.
        logger.info(
            "[%s.%s] found that %s %s (%s) no longer exists, and recorded it in the ledger",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    else:
        logger.info(
            "[%s.%s] destroyed %s %s (%s)",
            provider,
            service,
            resource_type,
            resource_name,
            _masked_resource_id(resource_id),
        )
    _record(False, service, provider, resource_type, resource_name, resource_id, billable=False)


@receiver(resource_applied, dispatch_uid="infrastructure_resource_applied")
def handle_resource_applied(sender, service, provider, kinds=None, **kwargs):
    """
    Log that Kubernetes resources were applied.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param kinds: The kinds of the manifest's resources, or None.
    :param kwargs: The signal's other arguments.
    """
    logger.info("[%s.%s] applied %s", provider, service, ", ".join(kinds or []))


@receiver(infrastructure_operation_failed, dispatch_uid="infrastructure_operation_failed")
def handle_infrastructure_operation_failed(sender, service, provider, operation=None, error=None, **kwargs):
    """
    Log that a service's operation failed.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param operation: The operation that failed, e.g. ``apply_manifest``.
    :param error: Why it failed.
    :param kwargs: The signal's other arguments.
    """
    logger.error("[%s.%s] %s failed: %s", provider, service, operation, error)


@receiver(email_sent, dispatch_uid="infrastructure_email_sent")
def handle_email_sent(sender, service, provider, subject=None, recipients=None, **kwargs):
    """
    Log that an email was sent.

    The recipients are logged masked, e.g. ``j****@example.com``.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param subject: The email's subject.
    :param recipients: The email's recipients.
    :param kwargs: The signal's other arguments.
    """
    logged_recipients = masked_recipients(recipients)
    logger.info("[%s.%s] sent '%s' to %s", provider, service, subject, logged_recipients)


@receiver(email_failed, dispatch_uid="infrastructure_email_failed")
def handle_email_failed(sender, service, provider, subject=None, recipients=None, error=None, **kwargs):
    """
    Log that an email could not be sent.

    The recipients are logged masked, e.g. ``j****@example.com``.

    :param sender: The service's class.
    :param service: The service's name, e.g. ``dns``.
    :param provider: The cloud provider's name, e.g. ``aws``.
    :param subject: The email's subject.
    :param recipients: The email's recipients.
    :param error: Why it failed.
    :param kwargs: The signal's other arguments.
    """
    logged_recipients = masked_recipients(recipients)
    logger.error(
        "[%s.%s] could not send '%s' to %s: %s",
        provider,
        service,
        subject,
        logged_recipients,
        error,
    )


@receiver(worker_starting, dispatch_uid=f"{__name__}.worker_starting")
def worker_starting_receiver(sender, tasks: list[str], **kwargs) -> None:
    """
    Run a Celery worker's startup checks when the worker starts.

    The checks log their results, and never prevent the worker from starting. See
    :func:`~smarter.apps.core.infrastructure.startup.run_worker_startup_checks`.

    :param sender: The Celery app's class.
    :param tasks: The names of the tasks that the worker runs, without Celery's own.
    :param kwargs: The signal's other arguments, which are ignored.
    """
    # pylint: disable=import-outside-toplevel
    from .startup import run_worker_startup_checks

    run_worker_startup_checks(tasks)
