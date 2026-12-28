"""
The database model of the infrastructure app: the ledger of the platform's cloud resources.

An operator needs to know what the platform has provisioned, and what the cloud bills for, without querying each cloud.
:class:`InfrastructureResource` is the answer: one row for each resource, which remains after the resource is destroyed.

**What the ledger contains**

- **Resources that the platform creates**: DNS zones and records, TLS certificates, and the billable resources of a
  Kubernetes manifest. The infrastructure services send a signal for each.
- **Resources that exist without the platform's involvement**: the Kubernetes cluster itself, its add-ons, node groups
  and nodes, and the volumes, load balancers, ingresses and cert-manager certificates of the environment's namespace.
  :mod:`smarter.apps.core.infrastructure.services.inventory` discovers them.

In both cases, :mod:`smarter.apps.core.infrastructure.receivers` writes the row, by calling
:meth:`InfrastructureResource.record_created` or :meth:`InfrastructureResource.record_destroyed`.
"""

from typing import Optional

from django.db import models
from django.utils import timezone

from smarter.lib.django.models import TimestampedModel


class InfrastructureResource(TimestampedModel):
    """
    One thing that the platform rents from a cloud provider, such as a DNS zone or a server.

    Smarter creates real infrastructure while people use it. Registering a custom domain creates a DNS zone, and
    running a self-hosted LLM creates servers. The provider bills for much of it until somebody deletes it, whether or
    not it is used. This model is the platform's inventory of it, as an organization keeps a register of the equipment
    that it leases. It answers an operator's questions:

    - What is Smarter running at our cloud provider now, and which of it are we paying for?
    - Which DNS zone was created for ``example.com``, and when?
    - Was the server that we needed for last term's course really deleted?

    The row is a record, and not a control: changing or deleting it does nothing to the real resource. Superusers read
    the rows in the web console's Infrastructure Resource list and in the Django admin, neither of which can change
    one. The receivers of the infrastructure signals create and update them, with :meth:`record_created` and
    :meth:`record_destroyed`.

    At most one active row is expected for each combination of ``provider``, ``resource_type`` and ``resource_name``,
    because :meth:`record_created` updates the active row if there is one. A resource that is destroyed and created
    again gets a second row, so the ledger keeps the history of the first. The database does not enforce the rule with a
    constraint.

    **Fields**

    - ``provider`` and ``service``: the provider and the infrastructure service that reported the resource, e.g. ``aws``
      and ``dns``.
    - ``resource_type`` and ``resource_name``: what the resource is, e.g. ``dns.zone`` and ``example.com``.
    - ``resource_id``: the provider's id, e.g. an ARN, or empty if the provider has not assigned one.
    - ``billable``: whether the provider bills for the resource itself. A node group is not billable, but its nodes are.
    - ``status`` and ``destroyed_at``: whether the resource exists, and the time at which its destruction was recorded.
    """

    class Status(models.TextChoices):
        """
        Whether the resource exists, according to the last signal about it.

        - ``active``: the resource was created or discovered, and has not been reported as gone.
        - ``destroyed``: a service destroyed the resource, or the inventory found that it no longer exists. The status
          is final: if the resource is created again, it gets a new row.
        """

        ACTIVE = "active", "Active"
        DESTROYED = "destroyed", "Destroyed"

    provider = models.CharField(max_length=32, help_text="The cloud provider, e.g. aws.")
    service = models.CharField(max_length=32, help_text="The infrastructure service, e.g. dns.")
    resource_type = models.CharField(max_length=64, help_text="The kind of resource, e.g. dns.zone.")
    resource_name = models.CharField(max_length=255, help_text="The resource's name, e.g. example.com.")
    resource_id = models.CharField(
        max_length=512, blank=True, default="", help_text="The provider's id of the resource, if any."
    )
    billable = models.BooleanField(default=False, help_text="Whether the provider bills for the resource.")
    status = models.CharField(max_length=16, choices=Status, default=Status.ACTIVE)
    destroyed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Infrastructure Resource"
        verbose_name_plural = "Infrastructure Resources"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["provider", "resource_type", "resource_name"]),
            models.Index(fields=["status", "billable"]),
        ]

    def __str__(self) -> str:
        """
        Return the provider, type, name and status of the resource.

        :returns: The text, in the format ``<provider> <type> <name> (<status>)``.
        """
        return f"{self.provider} {self.resource_type} {self.resource_name} ({self.status})"

    # pylint: disable=too-many-arguments
    @classmethod
    def record_created(
        cls,
        provider: str,
        service: str,
        resource_type: str,
        resource_name: str,
        resource_id: Optional[str] = None,
        billable: bool = False,
    ) -> "InfrastructureResource":
        """
        Record that a resource was created, updated or discovered.

        If the ledger already has an active row for the resource, the row is updated, so that the resource is not
        recorded twice.

        :param provider: The provider's name, e.g. ``aws``.
        :param service: The infrastructure service's name, e.g. ``dns``. It is stored only in a new row.
        :param resource_type: The resource's type, e.g. ``dns.zone``.
        :param resource_name: The resource's name, e.g. ``example.com``.
        :param resource_id: The provider's id of the resource, or None if it has none. None keeps the id of an existing
            row.
        :param billable: Whether the provider bills for the resource.
        :returns: The new or updated row.
        """
        resource = cls.objects.filter(
            provider=provider, resource_type=resource_type, resource_name=resource_name, status=cls.Status.ACTIVE
        ).first()
        if resource is None:
            return cls.objects.create(
                provider=provider,
                service=service,
                resource_type=resource_type,
                resource_name=resource_name,
                resource_id=resource_id or "",
                billable=billable,
            )
        resource.resource_id = resource_id or resource.resource_id
        resource.billable = billable
        resource.save(update_fields=["resource_id", "billable", "updated_at"])
        return resource

    # pylint: disable=too-many-arguments
    @classmethod
    def record_destroyed(
        cls,
        provider: str,
        service: str,
        resource_type: str,
        resource_name: str,
        resource_id: Optional[str] = None,
        billable: bool = False,
    ) -> "InfrastructureResource":
        """
        Record that a resource was destroyed, or no longer exists.

        A resource that has no active row, e.g. because it was created before the ledger existed, gets a new row whose
        status is already ``destroyed``.

        :param provider: The provider's name, e.g. ``aws``.
        :param service: The infrastructure service's name. It is stored only in a new row.
        :param resource_type: The resource's type, e.g. ``dns.zone``.
        :param resource_name: The resource's name, e.g. ``example.com``.
        :param resource_id: The provider's id of the resource, or None. It is stored only in a new row.
        :param billable: Whether the provider bills for the resource. It is stored only in a new row.
        :returns: The new or updated row.
        """
        now = timezone.now()
        resource = cls.objects.filter(
            provider=provider, resource_type=resource_type, resource_name=resource_name, status=cls.Status.ACTIVE
        ).first()
        if resource is None:
            return cls.objects.create(
                provider=provider,
                service=service,
                resource_type=resource_type,
                resource_name=resource_name,
                resource_id=resource_id or "",
                billable=billable,
                status=cls.Status.DESTROYED,
                destroyed_at=now,
            )
        resource.status = cls.Status.DESTROYED
        resource.destroyed_at = now
        resource.save(update_fields=["status", "destroyed_at", "updated_at"])
        return resource


__all__ = ["InfrastructureResource"]
