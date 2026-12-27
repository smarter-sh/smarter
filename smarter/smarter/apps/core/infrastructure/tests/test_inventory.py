"""
Test :mod:`smarter.apps.core.infrastructure.services.inventory`, its Celery task and its management command.

The cloud is the in-memory provider, and the cluster is an
:class:`~smarter.apps.core.infrastructure.services.InMemoryKubernetesService`, which lists its resources from a dict, so
nothing reaches real infrastructure.
"""

from io import StringIO
from typing import Optional
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.core.infrastructure.const import KubernetesResourceTypes
from smarter.apps.core.infrastructure.models import InfrastructureResource
from smarter.apps.core.infrastructure.services import (
    InMemoryKubernetesService,
    KubernetesService,
    configure_kubernetes,
)
from smarter.apps.core.infrastructure.services.base import DiscoveredResource
from smarter.apps.core.infrastructure.services.inventory import (
    KUBERNETES_SOURCES,
    discover,
    sync_inventory,
)
from smarter.apps.core.infrastructure.signals import (
    billable_resource_created,
    billable_resource_destroyed,
    billable_resource_destroying,
    resource_created,
    resource_destroyed,
)
from smarter.apps.core.infrastructure.tasks import sync_infrastructure_inventory
from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType

from .base import InfrastructureTestBase

MODULE = "smarter.apps.core.infrastructure.services.inventory"
COMMAND = "smarter.apps.core.infrastructure.management.commands.sync_infrastructure_inventory"
ENV = smarter_settings.environment_namespace
OTHER = "smarter-platform-other"


def item(
    name: str, namespace: str = "", spec: Optional[SmarterDictType] = None, status: Optional[SmarterDictType] = None
) -> SmarterDictType:
    """
    Return a Kubernetes resource, in the format of ``kubectl get -o json``.

    :param name: The resource's name.
    :param namespace: Its namespace, or an empty string for a cluster-wide resource.
    :param spec: Its ``spec``.
    :param status: Its ``status``.
    :returns: The resource.
    """
    return {"metadata": {"name": name, "namespace": namespace}, "spec": spec or {}, "status": status or {}}


def load_balanced(hostname: str = "", ip: str = "") -> SmarterDictType:
    """
    Return the ``status`` of a Service or an Ingress that has a load balancer.

    :param hostname: The load balancer's host name, which AWS provides.
    :param ip: The load balancer's IP address, which other clouds provide.
    :returns: The status.
    """
    return {"loadBalancer": {"ingress": [{"hostname": hostname, "ip": ip}]}}


class InventoryTestBase(InfrastructureTestBase):
    """
    The base class of the inventory's tests: a cluster in memory that contains a resource of each kind.

    The inventory compares the ledger with what really exists. Here, what exists is defined by ``setUp()``, so a test
    can add or remove a resource and then synchronize the ledger.

    **What setUp() sets**

    - ``provider.cluster_resources``: the cluster, an add-on and a node group, as the cloud provider reports them.
    - ``kubernetes``: the in-memory Kubernetes service, installed as the platform's. Its ``items`` contain nodes,
      volumes, services, ingresses and certificates, by kind.

    Some resources belong to the environment's namespace, :data:`ENV`, and others to the namespace :data:`OTHER` of a
    different environment in the same cluster, which the inventory must ignore.
    """

    def setUp(self):
        super().setUp()
        self.provider.cluster_resources = {
            str(KubernetesResourceTypes.CLUSTER): [
                DiscoveredResource(str(KubernetesResourceTypes.CLUSTER), "cluster", "arn:cluster", billable=True)
            ],
            str(KubernetesResourceTypes.ADDON): [
                DiscoveredResource(str(KubernetesResourceTypes.ADDON), "coredns", "arn:addon/coredns")
            ],
            str(KubernetesResourceTypes.NODEGROUP): [
                DiscoveredResource(str(KubernetesResourceTypes.NODEGROUP), "default", "arn:nodegroup/default")
            ],
        }
        self.kubernetes = InMemoryKubernetesService(provider_name=self.provider.provider_name)
        configure_kubernetes(lambda: self.kubernetes)
        self.kubernetes.items = {
            "node": [item("node-1", spec={"providerID": "aws:///us-east-1a/i-1"}), item("")],
            "persistentvolume": [
                item("pv-csi", spec={"csi": {"volumeHandle": "vol-1"}, "claimRef": {"namespace": ENV}}),
                item("pv-ebs", spec={"awsElasticBlockStore": {"volumeID": "vol-2"}, "claimRef": {"namespace": ENV}}),
                item("pv-other", spec={"csi": {"volumeHandle": "vol-3"}, "claimRef": {"namespace": OTHER}}),
                item("pv-unbound", spec={"csi": {"volumeHandle": "vol-4"}}),
            ],
            "service": [
                item("qdrant", ENV, {"type": "LoadBalancer"}, load_balanced(hostname="nlb.aws")),
                item("api", ENV, {"type": "ClusterIP"}),
                item("ingress-nginx", OTHER, {"type": "LoadBalancer"}, load_balanced(hostname="other.aws")),
            ],
            "ingress": [
                item("app.example.com", ENV, status=load_balanced(ip="10.0.0.1")),
                item("other.example.com", OTHER),
            ],
            "certificate": [
                item("app.example.com-tls", ENV, spec={"secretName": "app.example.com-tls"}),
                item("other.example.com-tls", OTHER),
            ],
        }

    def active(self, resource_type: KubernetesResourceTypes) -> dict[str, InfrastructureResource]:
        """
        Return the active rows of the ledger for one type of resource.

        :param resource_type: The type.
        :returns: The rows, by the name of the resource.
        """
        return {
            row.resource_name: row
            for row in InfrastructureResource.objects.filter(
                provider=self.provider.provider_name,
                resource_type=str(resource_type),
                status=InfrastructureResource.Status.ACTIVE,
            )
        }


class TestDiscover(InventoryTestBase):
    """
    Test which existing resources the inventory finds in the cloud and in the cluster.

    It finds the cluster, its add-ons, nodes, volumes, load balancers, ingresses and certificates, but omits those of
    other environments. A kind that cannot be listed is absent from the result, which distinguishes it from a kind that
    has no resources. The resources come from :class:`InventoryTestBase`.
    """

    def test_discover(self):
        resources = discover()
        self.assertEqual(set(resources), {str(t) for t in KubernetesResourceTypes})
        by_type = {t: {r.resource_name: r for r in rs} for t, rs in resources.items()}
        self.assertEqual(list(by_type["kubernetes.node"]), ["node-1"])
        self.assertEqual(by_type["kubernetes.node"]["node-1"].resource_id, "aws:///us-east-1a/i-1")
        self.assertTrue(by_type["kubernetes.node"]["node-1"].billable)
        self.assertEqual(set(by_type["kubernetes.persistentvolume"]), {"pv-csi", "pv-ebs"})
        self.assertEqual(by_type["kubernetes.persistentvolume"]["pv-csi"].resource_id, "vol-1")
        self.assertEqual(by_type["kubernetes.persistentvolume"]["pv-ebs"].resource_id, "vol-2")
        self.assertEqual(list(by_type["kubernetes.loadbalancer"]), ["qdrant"])
        self.assertEqual(by_type["kubernetes.loadbalancer"]["qdrant"].resource_id, "nlb.aws")
        self.assertEqual(list(by_type["kubernetes.ingress"]), ["app.example.com"])
        self.assertEqual(list(by_type["kubernetes.certificate"]), ["app.example.com-tls"])
        self.assertEqual(by_type["kubernetes.ingress"]["app.example.com"].resource_id, "10.0.0.1")
        self.assertFalse(by_type["kubernetes.ingress"]["app.example.com"].billable)
        self.assertEqual(by_type["kubernetes.certificate"]["app.example.com-tls"].resource_id, "app.example.com-tls")
        self.assertIn(("node", None), self.kubernetes.calls)
        self.assertIn(("persistentvolume", None), self.kubernetes.calls)
        self.assertIn(("service", ENV), self.kubernetes.calls)
        self.assertIn(("ingress", ENV), self.kubernetes.calls)
        self.assertIn(("certificate", ENV), self.kubernetes.calls)
        self.assertEqual(len(self.kubernetes.calls), len(KUBERNETES_SOURCES))

    def test_unlisted_kinds_are_left_out(self):
        """A kind that cannot be listed, e.g. without the cert-manager CRD, is absent, instead of empty."""
        del self.kubernetes.items["certificate"]
        self.kubernetes.items["ingress"] = []
        resources = discover()
        self.assertNotIn("kubernetes.certificate", resources)
        self.assertEqual(resources["kubernetes.ingress"], [])

    def test_provider_not_ready(self):
        self.provider.ready = False
        resources = discover()
        self.assertNotIn("kubernetes.cluster", resources)
        self.assertIn("kubernetes.node", resources)

    def test_failures_are_logged(self):
        with (
            patch.object(self.provider, "get_kubernetes_cluster_resources", side_effect=RuntimeError("boom")),
            patch.object(self.kubernetes, "find_resources", side_effect=RuntimeError("boom")),
            patch(f"{MODULE}.logger") as logger,
        ):
            self.assertEqual(discover(), {})
        self.assertEqual(logger.warning.call_count, 1 + len(KUBERNETES_SOURCES))

    def test_base_service_cannot_list(self):
        """The base class's ``find_resources()`` returns None, which means that nothing could be listed."""
        self.assertIsNone(KubernetesService.find_resources(self.kubernetes, "node"))


class TestSyncInventory(InventoryTestBase):
    """
    Test that the ledger is corrected to match the resources that really exist.

    A resource that the ledger lacks is recorded, and a row whose resource no longer exists becomes destroyed. The
    signals have ``reconciled=True``, because the platform only discovered these changes and did not make them. If the
    cluster cannot be read, the ledger does not change. The resources come from :class:`InventoryTestBase`.
    """

    def test_sync_records_what_exists(self):
        events = self.capture(billable_resource_created, resource_created)
        results = sync_inventory()
        self.assertEqual(results["kubernetes.node"], {"found": 1, "created": 1, "destroyed": 0})
        self.assertEqual(results["kubernetes.persistentvolume"]["created"], 2)
        self.assertEqual(self.active(KubernetesResourceTypes.CLUSTER)["cluster"].resource_id, "arn:cluster")
        self.assertTrue(self.active(KubernetesResourceTypes.CLUSTER)["cluster"].billable)
        self.assertFalse(self.active(KubernetesResourceTypes.ADDON)["coredns"].billable)
        self.assertEqual(self.active(KubernetesResourceTypes.NODE)["node-1"].service, "kubernetes")
        billable = {e["resource_type"] for e in self.sent(events, billable_resource_created)}
        free = {e["resource_type"] for e in self.sent(events, resource_created)}
        self.assertEqual(
            billable,
            {"kubernetes.cluster", "kubernetes.node", "kubernetes.persistentvolume", "kubernetes.loadbalancer"},
        )
        self.assertEqual(
            free, {"kubernetes.addon", "kubernetes.nodegroup", "kubernetes.ingress", "kubernetes.certificate"}
        )

    def test_sync_signals_are_reconciled(self):
        """The signals are marked as reconciled, because no service created or destroyed anything."""
        events = self.capture(billable_resource_created, resource_created)
        sync_inventory()
        self.assertTrue(events)
        self.assertTrue(all(kwargs["reconciled"] for _, kwargs in events))
        events = self.capture(billable_resource_destroying, billable_resource_destroyed, resource_destroyed)
        self.kubernetes.items["node"] = []
        sync_inventory()
        self.assertEqual(self.sent(events, billable_resource_destroying), [])
        self.assertTrue(self.sent(events, billable_resource_destroyed)[0]["reconciled"])

    def test_sync_is_idempotent(self):
        sync_inventory()
        events = self.capture(billable_resource_created, resource_created)
        results = sync_inventory()
        self.assertTrue(all(r["created"] == 0 and r["destroyed"] == 0 for r in results.values()))
        self.assertEqual(events, [])

    def test_sync_records_what_was_destroyed(self):
        sync_inventory()
        events = self.capture(billable_resource_destroyed, resource_destroyed)
        self.kubernetes.items["node"] = [item("node-2", spec={"providerID": "aws:///us-east-1a/i-2"})]
        self.kubernetes.items["ingress"] = []
        results = sync_inventory()
        self.assertEqual(results["kubernetes.node"], {"found": 1, "created": 1, "destroyed": 1})
        self.assertEqual(results["kubernetes.ingress"], {"found": 0, "created": 0, "destroyed": 1})
        self.assertEqual(list(self.active(KubernetesResourceTypes.NODE)), ["node-2"])
        destroyed = InfrastructureResource.objects.get(
            resource_type="kubernetes.node", resource_name="node-1", status=InfrastructureResource.Status.DESTROYED
        )
        self.assertIsNotNone(destroyed.destroyed_at)
        self.assertEqual(self.sent(events, billable_resource_destroyed)[0]["resource_id"], "aws:///us-east-1a/i-1")
        self.assertEqual(self.sent(events, resource_destroyed)[0]["resource_name"], "app.example.com")

    def test_unlisted_kinds_are_not_destroyed(self):
        """If the cluster is unavailable, its resources remain active in the ledger."""
        sync_inventory()
        self.kubernetes.items = {}
        self.provider.ready = False
        self.assertEqual(sync_inventory(), {})
        self.assertIn("node-1", self.active(KubernetesResourceTypes.NODE))
        self.assertIn("cluster", self.active(KubernetesResourceTypes.CLUSTER))

    def test_resource_id_is_updated(self):
        """A resource that was recorded by name gets its cloud id, e.g. the address of an Ingress's load balancer."""
        InfrastructureResource.record_created(
            provider=self.provider.provider_name,
            service="kubernetes",
            resource_type="kubernetes.ingress",
            resource_name="app.example.com",
            resource_id="app.example.com",
        )
        results = sync_inventory()
        self.assertEqual(results["kubernetes.ingress"]["created"], 0)
        self.assertEqual(self.active(KubernetesResourceTypes.INGRESS)["app.example.com"].resource_id, "10.0.0.1")


class TestSyncInventoryTask(InventoryTestBase):
    """
    Test the Celery task that synchronizes the ledger periodically.

    The task is called directly, as a function, so no worker is involved. The resources come from
    :class:`InventoryTestBase`.
    """

    def test_task(self):
        results = sync_infrastructure_inventory()
        self.assertEqual(results["kubernetes.cluster"]["created"], 1)
        self.assertIn("node-1", self.active(KubernetesResourceTypes.NODE))


class TestSyncInventoryCommand(InventoryTestBase):
    """
    Test the command ``manage.py sync_infrastructure_inventory``, with which an operator corrects the ledger.

    It prints, for each type, how many resources were found, newly recorded and no longer found. It reports that nothing
    could be listed, and exits with an error if the synchronization fails. The resources come from
    :class:`InventoryTestBase`.
    """

    def test_command(self):
        stdout = StringIO()
        call_command("sync_infrastructure_inventory", stdout=stdout)
        self.assertIn("kubernetes.node: 1 found, 1 newly recorded, 0 no longer found", stdout.getvalue())
        self.assertIn("node-1", self.active(KubernetesResourceTypes.NODE))

    def test_command_names_the_namespace(self):
        """The output names the namespace for namespaced resource types, but not for cluster-wide types."""
        stdout = StringIO()
        call_command("sync_infrastructure_inventory", stdout=stdout)
        lines = {line.split(":")[0]: line for line in stdout.getvalue().splitlines() if ":" in line}
        self.assertIn(f"in namespace {smarter_settings.environment_namespace}", lines["kubernetes.ingress"])
        self.assertNotIn("in namespace", lines["kubernetes.node"])

    def test_nothing_listed(self):
        stdout = StringIO()
        with patch(f"{COMMAND}.sync_inventory", return_value={}):
            call_command("sync_infrastructure_inventory", stdout=stdout)
        self.assertIn("Nothing could be listed", stdout.getvalue())

    def test_failure(self):
        with patch(f"{COMMAND}.sync_inventory", side_effect=RuntimeError("boom")):
            with self.assertRaises(SystemExit):
                call_command("sync_infrastructure_inventory", stdout=StringIO())
