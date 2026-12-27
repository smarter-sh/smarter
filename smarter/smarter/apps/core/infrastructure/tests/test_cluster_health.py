"""Test the models of :mod:`smarter.apps.core.infrastructure.cluster_health`, and the health that a provider reports."""

from smarter.apps.core.infrastructure.cluster_health import (
    AddonHealth,
    ClusterHealth,
    HealthIssue,
    version_key,
)
from smarter.apps.core.infrastructure.exceptions import InfrastructureNotReadyError

from .base import InfrastructureTestBase


class TestVersionKey(InfrastructureTestBase):
    """
    Test the function that orders the versions of cluster add-ons, ``version_key()``.

    EKS versions, such as ``v1.19.0-eksbuild.2``, must be compared by their numbers. Compared as text, ``v1.9.0`` would
    be newer than ``v1.19.0``. A version without numbers, such as ``latest``, has an empty key.
    """

    def test_versions_compare_by_their_numbers(self):
        self.assertEqual(version_key("v1.19.0-eksbuild.2"), (1, 19, 0, 2))
        self.assertLess(version_key("v1.9.0"), version_key("v1.19.0"), "as text, v1.9.0 would sort last")
        self.assertEqual(version_key("latest"), ())


class TestAddonHealth(InfrastructureTestBase):
    """
    Test whether a cluster add-on reports that a newer version is available.

    An update is available only if the latest version is known, and is newer than the installed version.
    """

    def test_update_available(self):
        self.assertTrue(AddonHealth(name="coredns", version="v1.9.0", latest_version="v1.11.0").update_available)
        self.assertFalse(AddonHealth(name="coredns", version="v1.11.0", latest_version="v1.11.0").update_available)
        self.assertFalse(AddonHealth(name="coredns", version="v1.11.0").update_available, "the latest is unknown")


class TestProviderClusterHealth(InfrastructureTestBase):
    """
    Test the cluster health that a cloud provider reports by default, with the in-memory provider.

    A provider that has no health report of its own builds one from the description of its cluster. A test can also give
    the in-memory provider a complete report. A provider that is not ready raises an exception in both cases.
    """

    def test_from_cluster_info(self):
        """Without a report of its own, a provider's health is built from the description of its cluster."""
        self.provider.cluster_info["health"] = {"issues": [{"code": "IamRoleNotFound", "message": "role"}, "junk"]}
        health = self.provider.get_kubernetes_cluster_health()
        self.assertEqual((health.status, health.version, health.platform_version), ("ACTIVE", "1.33", "memory"))
        self.assertEqual(health.issues, (HealthIssue(code="IamRoleNotFound", message="role"),))
        self.assertEqual(health.nodegroups, [])

    def test_configured(self):
        """The health that a test gives the provider is returned as a copy, so changing the result has no effect."""
        self.provider.cluster_health = ClusterHealth(name="test", addons=[AddonHealth(name="coredns")])
        health = self.provider.get_kubernetes_cluster_health()
        health.addons.clear()
        self.assertEqual(len(self.provider.get_kubernetes_cluster_health().addons), 1)

    def test_not_ready(self):
        self.provider.ready = False
        with self.assertRaises(InfrastructureNotReadyError):
            self.provider.get_kubernetes_cluster_health()
        self.provider.cluster_health = ClusterHealth(name="test")
        with self.assertRaises(InfrastructureNotReadyError):
            self.provider.get_kubernetes_cluster_health()
