"""
The signals of the infrastructure app: how the services report every change that they make to the infrastructure.

The infrastructure services send these signals, regardless of which cloud provider implements the services. A receiver
can therefore audit or meter the platform's infrastructure without depending on a cloud. The app's own receivers, in
:mod:`smarter.apps.core.infrastructure.receivers`, log the signals and write the ledger.

**What it provides**

- **Connections**: ``infrastructure_authenticated``, ``infrastructure_connected`` and their counterparts for a failure.
  They are sent when the state changes, not each time that it is checked.
- **Billable resources**: a signal before and after the creation of a resource that the provider bills for, and before
  and after its destruction.
- **Other resources**: ``resource_created`` and ``resource_destroyed``, sent only after the fact, and
  ``resource_applied`` for a Kubernetes manifest.
- **Email**: ``email_sent`` and ``email_failed``.
- **Failures**: ``infrastructure_operation_failed``, for any operation of a service.

**Arguments**

The sender is the service's class. Every signal has two arguments:

- ``service``: the name of the service, e.g. ``dns``
  (:class:`~smarter.apps.core.infrastructure.const.InfrastructureServiceNames`);
- ``provider``: the name of the provider, e.g. ``aws``.

The signals about a resource also have ``resource_type``, e.g. ``dns.zone``, and ``resource_name``, e.g.
``example.com``. All but ``billable_resource_creating`` have ``resource_id``, which can be None. The created and
destroyed signals have ``reconciled``, which is True when the inventory
(:mod:`smarter.apps.core.infrastructure.services.inventory`) discovered the change, e.g. a node that the cluster's
autoscaler added, and False when a service made it. The documentation of each signal lists its other arguments.

**Example**

.. code-block:: python

    from django.dispatch import receiver

    from smarter.apps.core.infrastructure.signals import billable_resource_created

    @receiver(billable_resource_created)
    def meter(sender, service, provider, resource_type, resource_name, resource_id, **kwargs):
        ...
"""

from django.dispatch import Signal

infrastructure_authenticated = Signal()
"""
Sent when a provider authenticates with its cloud, the first time and after a failure.

Arguments: ``service``, ``provider`` and ``identity`` (dict), the identity that the cloud reported, which can contain
the number of the account. Mask it before logging it.
"""

infrastructure_authentication_failed = Signal()
"""
Sent when a provider cannot authenticate with its cloud, the first time and after a success.

Arguments: ``service``, ``provider`` and ``error`` (str).
"""

infrastructure_connected = Signal()
"""
Sent when a service connects to its backend, e.g. a Kubernetes cluster, the first time and after a failure.

Arguments: ``service`` and ``provider``.
"""

infrastructure_connection_failed = Signal()
"""
Sent when a service cannot connect to its backend, the first time and after a success.

Arguments: ``service``, ``provider`` and ``error`` (str).
"""

billable_resource_creating = Signal()
"""
Sent before a service creates a resource for which its provider bills, e.g. a DNS zone.

Arguments: ``service``, ``provider``, ``resource_type`` and ``resource_name``.
"""

billable_resource_created = Signal()
"""
Sent after a service created a resource for which its provider bills, or the inventory discovered one.

Arguments: ``service``, ``provider``, ``resource_type``, ``resource_name``, ``resource_id`` and ``reconciled`` (bool).
"""

billable_resource_destroying = Signal()
"""
Sent before a service destroys a resource for which its provider bills.

Arguments: ``service``, ``provider``, ``resource_type``, ``resource_name`` and ``resource_id``.
"""

billable_resource_destroyed = Signal()
"""
Sent after a service destroyed a resource for which its provider bills, or the inventory found that one is gone.

Arguments: ``service``, ``provider``, ``resource_type``, ``resource_name``, ``resource_id`` and ``reconciled`` (bool).
"""

resource_created = Signal()
"""
Sent after a resource that is not billed for by itself was created or discovered, e.g. a DNS record or a certificate.

Arguments: ``service``, ``provider``, ``resource_type``, ``resource_name``, ``resource_id`` and ``reconciled`` (bool).
"""

resource_destroyed = Signal()
"""
Sent after a resource that is not billed for by itself was destroyed, or found to be gone.

Arguments: ``service``, ``provider``, ``resource_type``, ``resource_name``, ``resource_id`` and ``reconciled`` (bool).
"""

resource_applied = Signal()
"""
Sent after the Kubernetes cluster accepted a manifest, which can create or update several resources.

Arguments: ``service``, ``provider`` and ``kinds`` (list[str]), the kinds of the manifest's resources.
"""

infrastructure_operation_failed = Signal()
"""
Sent when an operation of a service fails, before the exception is raised.

Arguments: ``service``, ``provider``, ``operation`` (str), e.g. ``apply_manifest``, and ``error`` (str).
"""

email_sent = Signal()
"""
Sent after the email backend accepted an email.

It does not mean that the email reached its recipients.

Arguments: ``service``, ``provider``, ``subject`` (str) and ``recipients`` (list[str]).
"""

email_failed = Signal()
"""
Sent when an email cannot be sent.

Arguments: ``service``, ``provider``, ``subject`` (str), ``recipients`` (list[str]) and ``error`` (str).
"""

__all__ = [
    "billable_resource_created",
    "billable_resource_creating",
    "billable_resource_destroyed",
    "billable_resource_destroying",
    "email_failed",
    "email_sent",
    "infrastructure_authenticated",
    "infrastructure_authentication_failed",
    "infrastructure_connected",
    "infrastructure_connection_failed",
    "infrastructure_operation_failed",
    "resource_applied",
    "resource_created",
    "resource_destroyed",
]
