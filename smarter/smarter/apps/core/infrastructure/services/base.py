"""
The base class of the infrastructure services: the behavior that every service has, whoever implements it.

The services differ in what they do, but the platform must be able to log, audit and handle the errors of all of them in
the same way. :class:`InfrastructureService` implements what they have in common, so that a new service or a new cloud
provider contains only its own operations.

**What it provides**

- **An identity** in signals and logs: :attr:`~InfrastructureService.service_name` and
  :attr:`~InfrastructureService.provider_name`.
- **Signals**: :meth:`~InfrastructureService.send` sends the signals of :mod:`smarter.apps.core.infrastructure.signals`,
  and the methods from :meth:`~InfrastructureService.creating_resource` to
  :meth:`~InfrastructureService.destroyed_resource` select the right one for each stage of a resource's life.
- **Error handling**: :meth:`~InfrastructureService.operation` converts an exception of a provider's SDK to the
  exception of the service, so that the platform never depends on an SDK.
- **A guard for the unit tests**: :func:`refuse_in_unit_tests` prevents a test from reaching real infrastructure.
- **A description of a resource that was found**: :class:`DiscoveredResource`, for the inventory
  (:mod:`smarter.apps.core.infrastructure.services.inventory`).

**How it works**

This is how :meth:`~smarter.apps.core.infrastructure.services.dns.DNSService.get_or_create_zone` creates a zone:

.. code-block:: python

    resource = self.creating_resource("dns.zone", "example.com", billable=True)  # sends billable_resource_creating
    with self.operation("create_zone"):  # an SDK's error becomes a DNSServiceError
        zone = self._create_zone("example.com")
    self.created_resource(resource, resource_id=zone.id)  # sends billable_resource_created
"""

from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Optional

from django.dispatch import Signal

from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest import running_unit_tests

from ..exceptions import (
    InfrastructureConfigurationError,
    InfrastructureNotReadyError,
    SmarterInfrastructureError,
)
from ..signals import (
    billable_resource_created,
    billable_resource_creating,
    billable_resource_destroyed,
    billable_resource_destroying,
    infrastructure_connected,
    infrastructure_connection_failed,
    infrastructure_operation_failed,
    resource_created,
    resource_destroyed,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])


def refuse_in_unit_tests(what: str, allow_in_tests: bool = False) -> None:
    """
    Raise an exception if real infrastructure is about to be used in the unit tests.

    The cloud credentials and the kubeconfig of the Smarter containers are real, and can create billable resources. A
    service that is implemented with real infrastructure calls this function before it connects. A test has three
    options:

    - install a fake, e.g. :class:`~smarter.apps.core.infrastructure.providers.memory.InMemoryProvider` with
      :func:`~smarter.apps.core.infrastructure.providers.configure_provider`;
    - mock the backend, and pass ``allow_in_tests=True`` to the service;
    - use the real infrastructure deliberately, in a test that is tagged :data:`~smarter.tests.runner.INFRASTRUCTURE`,
      which also passes ``allow_in_tests=True``.

    :param what: The infrastructure that is refused, for the error message, e.g. ``AWS``.
    :param allow_in_tests: True to permit it.
    :raises InfrastructureConfigurationError: In the unit tests, unless ``allow_in_tests`` is True.
    """
    if running_unit_tests() and not allow_in_tests:
        raise InfrastructureConfigurationError(
            f"Refusing to reach {what} from the unit tests. Install a fake, e.g. with "
            "smarter.apps.core.infrastructure.providers.configure_provider(), or pass allow_in_tests=True."
        )


@dataclass
class DiscoveredResource:
    """
    A resource that exists in the platform's infrastructure, regardless of what created it, e.g. a Kubernetes node.

    The inventory creates one for each Kubernetes resource that it lists, and the cloud provider creates one for the
    cluster and for each of its add-ons and node groups.
    :func:`~smarter.apps.core.infrastructure.services.inventory.reconcile` compares them with the ledger, and discards
    them.

    **Fields**

    - ``resource_type``: the type under which the ledger records the resource, e.g. ``kubernetes.node``.
    - ``resource_name``: the name that identifies the resource within its type. The comparison with the ledger uses the
      name, not the id.
    - ``resource_id``: the provider's id, e.g. an ARN, or empty if the provider has not assigned one.
    - ``billable``: whether the provider bills for the resource itself.
    """

    resource_type: str
    resource_name: str
    resource_id: str = ""
    billable: bool = False


class InfrastructureService(ABC, SmarterHelperMixin):
    """
    The base class of every infrastructure service and of the cloud providers.

    A subclass, such as :class:`~smarter.apps.core.infrastructure.services.dns.DNSService`, defines the operations of
    one kind of infrastructure, and sets :attr:`service_name` and :attr:`error_class`. Its own subclasses implement the
    operations with a particular backend, and must implement :attr:`ready`.

    **Writing an operation**

    1. Call :meth:`require_ready`, so that an unconfigured service fails with a clear exception.
    2. Call the backend within :meth:`operation`, which reports and translates its errors.
    3. If the operation creates or destroys a resource, surround it with :meth:`creating_resource` and
       :meth:`created_resource`, or with :meth:`destroying_resource` and :meth:`destroyed_resource`.

    :param provider_name: The name of the provider that implements the service, e.g. ``aws``. A service that does not
        depend on a cloud uses the name of its backend, e.g. ``smtp`` or ``loki``.
    """

    service_name: str = "service"
    """The name of the service in signals and logs, see :class:`~smarter.apps.core.infrastructure.const.InfrastructureServiceNames`."""

    error_class: type[SmarterInfrastructureError] = SmarterInfrastructureError
    """The exception that :meth:`operation` raises for a provider's errors."""

    def __init__(self, provider_name: str, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider_name = str(provider_name)
        self._connected: Optional[bool] = None

    def __str__(self) -> str:
        """
        Return the names of the provider and the service.

        :returns: The text, in the format ``<provider>.<service>``.
        """
        return f"{self.provider_name}.{self.service_name}"

    def __repr__(self) -> str:
        """
        Return a representation for debugging, with the class, the provider and the service.

        :returns: The representation.
        """
        return f"<{self.__class__.__name__} provider={self.provider_name} service={self.service_name}>"

    @property
    @abstractmethod
    def ready(self) -> bool:
        """Whether the service can be used, i.e. it is configured, and authenticated if its backend requires that."""

    def require_ready(self) -> None:
        """
        Raise an exception unless the service is ready.

        :raises InfrastructureNotReadyError: If :attr:`ready` is False.
        """
        if not self.ready:
            raise InfrastructureNotReadyError(f"The {self} infrastructure service is not ready.")

    # --------------------------------------------------------------------------
    # signals
    # --------------------------------------------------------------------------
    def send(self, signal: Signal, **kwargs) -> None:
        """
        Send an infrastructure signal, with the class of the service as its sender.

        :param signal: One of the signals of :mod:`smarter.apps.core.infrastructure.signals`.
        :param kwargs: The signal's arguments, other than ``service`` and ``provider``, which this method adds.
        """
        signal.send(sender=self.__class__, service=str(self.service_name), provider=self.provider_name, **kwargs)

    def connection_state(self, connected: bool, error: Optional[str] = None) -> bool:
        """
        Record whether the service is connected to its backend, and send a signal if the state changed.

        The signal is :data:`~smarter.apps.core.infrastructure.signals.infrastructure_connected` or
        :data:`~smarter.apps.core.infrastructure.signals.infrastructure_connection_failed`. A check that confirms the
        previous state sends nothing.

        :param connected: Whether the service is connected.
        :param error: The reason that it is not connected, or None.
        :returns: ``connected``, so that an implementation of :attr:`ready` can return the result directly.
        """
        if connected != self._connected:
            if connected:
                self.send(infrastructure_connected)
            else:
                self.send(infrastructure_connection_failed, error=error or "not connected")
        self._connected = connected
        return connected

    def creating_resource(
        self, resource_type: str, resource_name: str, billable: bool = False, **kwargs: Any
    ) -> SmarterDictType:
        """
        Announce that a resource is about to be created.

        Only a billable resource has a signal at this stage, ``billable_resource_creating``, so that something that
        costs money is recorded before it exists.

        :param resource_type: The resource's type, e.g. ``dns.zone``.
        :param resource_name: The resource's name, e.g. ``example.com``.
        :param billable: Whether the provider bills for the resource.
        :param kwargs: Additional values to include in the result. No signal contains them.
        :returns: The description of the resource, which the caller passes to :meth:`created_resource`.
        """
        resource = {"resource_type": resource_type, "resource_name": resource_name, "billable": billable, **kwargs}
        if billable:
            self.send(billable_resource_creating, resource_type=resource_type, resource_name=resource_name)
        return resource

    def created_resource(
        self, resource: SmarterDictType, resource_id: Optional[str] = None, reconciled: bool = False
    ) -> None:
        """
        Announce that a resource was created, which also records it in the ledger.

        :param resource: The description that :meth:`creating_resource` returned.
        :param resource_id: The provider's id of the resource, or None if it has none.
        :param reconciled: True if the inventory discovered a resource that already exists, e.g. a node that the
            cluster's autoscaler added, or False if this service created it.
        """
        signal = billable_resource_created if resource["billable"] else resource_created
        self.send(
            signal,
            resource_type=resource["resource_type"],
            resource_name=resource["resource_name"],
            resource_id=resource_id,
            reconciled=reconciled,
        )

    def destroying_resource(
        self, resource_type: str, resource_name: str, resource_id: Optional[str] = None, billable: bool = False
    ) -> SmarterDictType:
        """
        Announce that a resource is about to be destroyed.

        Only a billable resource has a signal at this stage, ``billable_resource_destroying``.

        :param resource_type: The resource's type, e.g. ``dns.zone``.
        :param resource_name: The resource's name, e.g. ``example.com``.
        :param resource_id: The provider's id of the resource, or None if it has none.
        :param billable: Whether the provider bills for the resource.
        :returns: The description of the resource, which the caller passes to :meth:`destroyed_resource`.
        """
        resource = {
            "resource_type": resource_type,
            "resource_name": resource_name,
            "resource_id": resource_id,
            "billable": billable,
        }
        if billable:
            self.send(
                billable_resource_destroying,
                resource_type=resource_type,
                resource_name=resource_name,
                resource_id=resource_id,
            )
        return resource

    def destroyed_resource(self, resource: SmarterDictType, reconciled: bool = False) -> None:
        """
        Announce that a resource was destroyed, which also records it in the ledger.

        :param resource: The description that :meth:`destroying_resource` returned.
        :param reconciled: True if the inventory found that the resource no longer exists, or False if this service
            destroyed it.
        """
        signal = billable_resource_destroyed if resource["billable"] else resource_destroyed
        self.send(
            signal,
            resource_type=resource["resource_type"],
            resource_name=resource["resource_name"],
            resource_id=resource["resource_id"],
            reconciled=reconciled,
        )

    # --------------------------------------------------------------------------
    # error handling
    # --------------------------------------------------------------------------
    @contextmanager
    def operation(self, name: str) -> Generator[None]:
        """
        Run a block of code as an operation of the service, and translate its exceptions.

        An infrastructure exception is raised again unchanged. Any other exception, such as one of a cloud SDK, is
        raised as the service's :attr:`error_class`, with the original as its cause. In both cases,
        :data:`~smarter.apps.core.infrastructure.signals.infrastructure_operation_failed` is sent first.

        .. code-block:: python

            with self.operation("create_zone"):
                response = self.client.create_hosted_zone(...)

        :param name: The name of the operation, for the signal and the error message, e.g. ``create_zone``.
        :raises SmarterInfrastructureError: If the block fails.
        """
        try:
            yield
        except SmarterInfrastructureError as e:
            self.send(infrastructure_operation_failed, operation=name, error=str(e))
            raise
        except Exception as e:
            self.send(infrastructure_operation_failed, operation=name, error=str(e))
            raise self.error_class(f"{self} {name} failed: {e}") from e


__all__ = ["DiscoveredResource", "InfrastructureService", "refuse_in_unit_tests"]
