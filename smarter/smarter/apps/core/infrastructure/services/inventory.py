"""
The inventory: how the ledger learns of resources that the platform did not create itself.

The infrastructure services record in the ledger,
:class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`, what they create and destroy. Much of the
infrastructure changes without them: Terraform provisions the Kubernetes cluster with its add-ons and node groups, the
autoscaler adds and removes nodes, and cert-manager issues certificates. The inventory lists what exists, and corrects
the ledger.

**What it provides**

- :func:`sync_inventory`: the complete reconciliation. A Celery task runs it every 15 minutes
  (:func:`smarter.apps.core.infrastructure.tasks.sync_infrastructure_inventory`), and ``manage.py
  sync_infrastructure_inventory`` runs it on demand.
- :func:`discover`: the resources that exist. The cloud provider describes the cluster, its add-ons and node groups, and
  each :class:`InventorySource` of :data:`KUBERNETES_SOURCES` lists one kind of Kubernetes resource.
- :func:`reconcile`: the comparison of one resource type with the ledger.

**How it works**

For example, the autoscaler replaces the node ``node-a`` with ``node-b``:

1. :func:`discover` lists the nodes, and finds only ``node-b``.
2. :func:`reconcile` finds that the ledger has an active row only for ``node-a``.
3. It sends ``billable_resource_created`` for ``node-b`` and ``billable_resource_destroyed`` for ``node-a``, both with
   ``reconciled=True``. The receivers of the signals update the ledger, as they do for any other change.

**Rules**

- **Nothing is created or destroyed** in the cloud or in the cluster.
- **A type that cannot be listed is skipped**, e.g. because the cluster is unavailable. Its rows are left unchanged
  instead of being recorded as destroyed.
- **Only the environment's own resources are recorded**, because several environments share the cluster: those of the
  namespace ``smarter_settings.environment_namespace``. The exceptions are the cluster, its add-ons, node groups and
  nodes.
"""

from dataclasses import dataclass
from typing import Callable, Optional

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from ..const import KubernetesResourceTypes
from ..models import InfrastructureResource
from . import infrastructure
from .base import DiscoveredResource
from .kubernetes import KubernetesService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])


def _spec(item: SmarterDictType) -> SmarterDictType:
    """
    Return the ``spec`` of a Kubernetes resource.

    :param item: The resource, as ``kubectl get -o json`` returns it.
    :returns: The ``spec``, or an empty dict if the resource has none.
    """
    spec = item.get("spec") or {}
    return spec


def _name(item: SmarterDictType) -> str:
    """
    Return the ``metadata.name`` of a Kubernetes resource.

    :param item: The resource.
    :returns: The name, or an empty string if the resource has none.
    """
    metadata = item.get("metadata") or {}
    name = metadata.get("name", "")
    return str(name)


def _load_balancer_hostname(item: SmarterDictType) -> str:
    """
    Return the address of the cloud load balancer of an Ingress or a Service.

    :param item: The Ingress or Service.
    :returns: The hostname, or else the IP address, or an empty string if the load balancer has not been assigned yet.
    """
    status = item.get("status") or {}
    load_balancer = status.get("loadBalancer") or {}
    ingress = load_balancer.get("ingress") or [{}]
    first_ingress = ingress[0]
    hostname = first_ingress.get("hostname")
    if hostname:
        return str(hostname)
    ip_address = first_ingress.get("ip")
    if ip_address:
        return str(ip_address)
    return ""


def _volume_id(item: SmarterDictType) -> str:
    """
    Return the cloud's id of the volume behind a PersistentVolume, e.g. the id of an EBS volume.

    :param item: The PersistentVolume, provisioned by a CSI driver or by the older ``awsElasticBlockStore``.
    :returns: The id, or an empty string for any other kind of volume.
    """
    spec = _spec(item)
    csi = spec.get("csi") or {}
    volume_handle = csi.get("volumeHandle")
    if volume_handle:
        return str(volume_handle)
    ebs = spec.get("awsElasticBlockStore") or {}
    ebs_volume_id = ebs.get("volumeID")
    if ebs_volume_id:
        return str(ebs_volume_id)
    return ""


def _claimed_by_environment(item: SmarterDictType) -> bool:
    """
    Return whether a PersistentVolume is bound to a claim in the environment's namespace.

    :param item: The PersistentVolume. It is not namespaced itself, but its claim is.
    :returns: True if the claim belongs to this environment.
    """
    claim = _spec(item).get("claimRef") or {}
    return claim.get("namespace") == smarter_settings.environment_namespace


def _node_provider_id(item: SmarterDictType) -> str:
    """
    Return the cloud's id of a node, e.g. that of its EC2 instance.

    :param item: The Node.
    :returns: Its ``spec.providerID``, or an empty string.
    """
    provider_id = _spec(item).get("providerID", "")
    return str(provider_id)


def _is_load_balancer_service(item: SmarterDictType) -> bool:
    """
    Return whether a Service provisions a cloud load balancer.

    :param item: The Service.
    :returns: True if its type is ``LoadBalancer``.
    """
    service_type = _spec(item).get("type")
    return service_type == "LoadBalancer"


def _certificate_secret_name(item: SmarterDictType) -> str:
    """
    Return the name of the Secret in which cert-manager stores a certificate.

    :param item: The cert-manager Certificate.
    :returns: Its ``spec.secretName``, or an empty string.
    """
    secret_name = _spec(item).get("secretName", "")
    return str(secret_name)


@dataclass
class InventorySource:
    """
    One kind of Kubernetes resource that the inventory lists, and the rules for recording it in the ledger.

    :data:`KUBERNETES_SOURCES` contains one source for each kind: nodes, volumes, load balancers, ingresses and
    certificates. :func:`discover` calls :meth:`find` on each. To add a kind to the inventory, add a source to the list,
    and its type to :class:`~smarter.apps.core.infrastructure.const.KubernetesResourceTypes`.

    **Fields**

    - ``resource_type``: the type under which the ledger records the resource, e.g. ``kubernetes.loadbalancer``.
    - ``kind``: the Kubernetes kind that is listed, e.g. ``service``. It can differ from the type, because a load
      balancer is a Service of a particular type.
    - ``namespaced``: whether to list only the environment's namespace, or the entire cluster for a kind that has no
      namespace.
    - ``billable``: whether the cloud bills for the resource.
    - ``resource_id``: a function that returns the cloud's id of a resource.
    - ``include``: a function that returns whether to record a resource. The default records all of them.

    Resources are recorded under the same names as those that the Kubernetes service uses, e.g. when it deletes an
    Ingress, so that both refer to the same row.
    """

    resource_type: str
    kind: str
    namespaced: bool
    billable: bool
    resource_id: Callable[[SmarterDictType], str]
    include: Callable[[SmarterDictType], bool] = lambda item: True

    def find(self, kubernetes: KubernetesService) -> Optional[list[DiscoveredResource]]:
        """
        List the resources of this source that exist.

        :param kubernetes: The Kubernetes service with which to list them.
        :returns: The resources that have a name and that ``include`` accepts, or None if the kind could not be listed.
        """
        namespace = smarter_settings.environment_namespace if self.namespaced else None
        items = kubernetes.find_resources(self.kind, namespace)
        if items is None:
            return None
        return [
            DiscoveredResource(self.resource_type, _name(item), self.resource_id(item), self.billable)
            for item in items
            if _name(item) and self.include(item)
        ]


KUBERNETES_SOURCES: list[InventorySource] = [
    InventorySource(
        str(KubernetesResourceTypes.NODE),
        "node",
        namespaced=False,
        billable=True,
        resource_id=_node_provider_id,
    ),
    InventorySource(
        str(KubernetesResourceTypes.PERSISTENT_VOLUME),
        "persistentvolume",
        namespaced=False,
        billable=True,
        resource_id=_volume_id,
        include=_claimed_by_environment,
    ),
    InventorySource(
        str(KubernetesResourceTypes.LOAD_BALANCER),
        "service",
        namespaced=True,
        billable=True,
        resource_id=_load_balancer_hostname,
        include=_is_load_balancer_service,
    ),
    InventorySource(
        str(KubernetesResourceTypes.INGRESS),
        "ingress",
        namespaced=True,
        billable=False,
        resource_id=_load_balancer_hostname,
    ),
    InventorySource(
        str(KubernetesResourceTypes.CERTIFICATE),
        "certificate",
        namespaced=True,
        billable=False,
        resource_id=_certificate_secret_name,
    ),
]
"""The kinds of Kubernetes resource that the inventory lists.

:func:`discover` reads each in turn.
"""


def discover() -> dict[str, list[DiscoveredResource]]:
    """
    List the resources of the platform's Kubernetes cluster, from the cloud provider and from the cluster itself.

    A failure to list one type is logged, and does not prevent the others from being listed.

    :returns: The resources, by resource type. A type that could not be listed is omitted, and one that has no resources
        is an empty list.
    """
    retval: dict[str, list[DiscoveredResource]] = {}
    try:
        retval.update(infrastructure.provider.get_kubernetes_cluster_resources())
    # pylint: disable=broad-except
    except Exception as e:
        logger.warning("could not list the cluster's cloud resources: %s", e)
    kubernetes = infrastructure.kubernetes
    for source in KUBERNETES_SOURCES:
        try:
            resources = source.find(kubernetes)
        # pylint: disable=broad-except
        except Exception as e:
            logger.warning("could not list %s: %s", source.resource_type, e)
            continue
        if resources is not None:
            retval[source.resource_type] = resources
    return retval


def reconcile(service: KubernetesService, resource_type: str, resources: list[DiscoveredResource]) -> dict[str, int]:
    """
    Correct the ledger's active rows of one resource type, so that they match the resources that exist.

    It sends the created or destroyed signal for each difference, with ``reconciled=True``, and the receivers write the
    ledger. If only the id of a resource changed, e.g. because an Ingress has received its load balancer, the row is
    updated directly.

    :param service: The Kubernetes service, which sends the signals. Only the rows of its provider are compared.
    :param resource_type: The resource type, e.g. ``kubernetes.node``.
    :param resources: The resources of the type that exist.
    :returns: Three counts: ``found``, the resources that exist, and ``created`` and ``destroyed``, the changes that
        were recorded.
    """
    found = {resource.resource_name: resource for resource in resources}
    active = {
        row.resource_name: row
        for row in InfrastructureResource.objects.filter(
            provider=service.provider_name, resource_type=resource_type, status=InfrastructureResource.Status.ACTIVE
        )
    }
    created = destroyed = 0
    for name, resource in found.items():
        row = active.get(name)
        if row is None:
            signal_args = {"resource_type": resource_type, "resource_name": name, "billable": resource.billable}
            service.created_resource(signal_args, resource_id=resource.resource_id or None, reconciled=True)
            created += 1
        elif resource.resource_id and row.resource_id != resource.resource_id:
            # e.g. an Ingress that the service recorded by name, which now has its load balancer.
            row.resource_id = resource.resource_id
            row.save(update_fields=["resource_id", "updated_at"])
    for name, row in active.items():
        if name not in found:
            # it is already gone, so nothing is "destroying" it: only its disappearance is recorded.
            gone = {
                "resource_type": resource_type,
                "resource_name": name,
                "resource_id": row.resource_id,
                "billable": row.billable,
            }
            service.destroyed_resource(gone, reconciled=True)
            destroyed += 1
    return {"found": len(found), "created": created, "destroyed": destroyed}


def sync_inventory() -> dict[str, dict[str, int]]:
    """
    Reconcile the ledger with all the resources of the platform's Kubernetes cluster.

    :returns: The counts of :func:`reconcile`, by resource type. A type that could not be listed is omitted.
    """
    kubernetes = infrastructure.kubernetes
    retval = {
        resource_type: reconcile(kubernetes, resource_type, resources)
        for resource_type, resources in discover().items()
    }
    logger.info("%s", retval)
    return retval


__all__ = ["KUBERNETES_SOURCES", "InventorySource", "discover", "reconcile", "sync_inventory"]
