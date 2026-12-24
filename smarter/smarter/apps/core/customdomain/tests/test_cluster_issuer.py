"""
Test :mod:`smarter.apps.core.customdomain.cluster_issuer`, a custom domain's cert-manager ClusterIssuer.

The infrastructure services are replaced with an in-memory Kubernetes cluster: nothing reaches a real one.
"""

from unittest.mock import MagicMock, patch

import yaml

from smarter.apps.core.customdomain import cluster_issuer
from smarter.apps.core.infrastructure.services.kubernetes import (
    InMemoryKubernetesService,
)
from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

DOMAIN_NAME = "example.com"
HOSTED_ZONE_ID = "Z0000000000ISSUER"


def issuer_with(conditions: list[SmarterDictType]) -> SmarterDictType:
    """A ClusterIssuer of :data:`DOMAIN_NAME`, as kubectl returns it, with its status conditions."""
    return {
        "kind": "ClusterIssuer",
        "metadata": {"name": cluster_issuer.cluster_issuer_name(DOMAIN_NAME)},
        "status": {"conditions": conditions},
    }


class TestClusterIssuer(SmarterTestBase):
    """Test the manifest of a custom domain's ClusterIssuer, and its creation, readiness and deletion."""

    def setUp(self):
        super().setUp()
        self.kubernetes = InMemoryKubernetesService()
        patcher = patch.object(cluster_issuer, "infrastructure", MagicMock(kubernetes=self.kubernetes))
        patcher.start()
        self.addCleanup(patcher.stop)

    def manifest(self) -> SmarterDictType:
        text = cluster_issuer.cluster_issuer_manifest(DOMAIN_NAME, HOSTED_ZONE_ID)
        return yaml.safe_load(text)

    def test_name(self):
        """Its name starts with the environment's namespace, so environments never share or delete one."""
        name = cluster_issuer.cluster_issuer_name(DOMAIN_NAME)
        self.assertEqual(name, f"{smarter_settings.environment_namespace}-{DOMAIN_NAME}")

    def test_manifest(self):
        """It answers DNS-01 challenges for the domain, in the domain's own zone, and is cluster-scoped."""
        manifest = self.manifest()
        self.assertEqual(manifest["kind"], "ClusterIssuer")
        self.assertNotIn("namespace", manifest["metadata"])
        self.assertEqual(manifest["metadata"]["name"], cluster_issuer.cluster_issuer_name(DOMAIN_NAME))
        acme = manifest["spec"]["acme"]
        self.assertEqual(acme["privateKeySecretRef"]["name"], cluster_issuer.account_key_secret_name())
        solvers = acme["solvers"]
        self.assertEqual(len(solvers), 1)
        self.assertEqual(solvers[0]["selector"]["dnsZones"], [DOMAIN_NAME])
        route53 = solvers[0]["dns01"]["route53"]
        self.assertEqual(route53["hostedZoneID"], HOSTED_ZONE_ID)
        self.assertTrue(route53["region"])

    def test_manifest_without_a_region(self):
        """Route53 is global, so a platform without a region still gets a valid issuer."""
        with patch.object(cluster_issuer, "smarter_settings", MagicMock(aws_region=None)):
            text = cluster_issuer.cluster_issuer_manifest(DOMAIN_NAME, HOSTED_ZONE_ID)
        region = yaml.safe_load(text)["spec"]["acme"]["solvers"][0]["dns01"]["route53"]["region"]
        self.assertEqual(region, cluster_issuer.DEFAULT_AWS_REGION)

    def test_apply(self):
        cluster_issuer.apply_cluster_issuer(DOMAIN_NAME, HOSTED_ZONE_ID)
        self.assertEqual(len(self.kubernetes.manifests), 1)
        self.assertIn(HOSTED_ZONE_ID, self.kubernetes.manifests[0])

    def test_ready(self):
        self.kubernetes.items["clusterissuer"] = [issuer_with([{"type": "Ready", "status": "True"}])]
        self.assertTrue(cluster_issuer.cluster_issuer_ready(DOMAIN_NAME))

    def test_not_ready(self):
        cases = {
            "missing": [],
            "not ready": [issuer_with([{"type": "Ready", "status": "False"}])],
            "no ready condition": [issuer_with([{"type": "Other", "status": "True"}])],
            "no status": [{"metadata": {"name": cluster_issuer.cluster_issuer_name(DOMAIN_NAME)}}],
        }
        for case, items in cases.items():
            with self.subTest(case=case):
                self.kubernetes.items["clusterissuer"] = items
                self.assertFalse(cluster_issuer.cluster_issuer_ready(DOMAIN_NAME))

    def test_delete(self):
        self.kubernetes.items["clusterissuer"] = [issuer_with([])]
        self.assertTrue(cluster_issuer.delete_cluster_issuer_of(DOMAIN_NAME))
        self.assertEqual(self.kubernetes.items["clusterissuer"], [])
        # one that does not exist counts as deleted.
        self.assertTrue(cluster_issuer.delete_cluster_issuer_of(DOMAIN_NAME))
