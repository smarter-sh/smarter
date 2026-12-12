"""
Test :mod:`smarter.apps.llmclient.tasks.utils`.

The infrastructure services are mocked: nothing is read or applied.
"""

from unittest.mock import patch

from smarter.apps.llmclient.tasks.utils import apply_ingress_manifest
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.llmclient.tasks.utils"


class TestTaskUtils(SmarterTestBase):
    """Test apply_ingress_manifest()."""

    def test_apply_ingress_manifest(self):
        """Test that the ingress manifest of a hostname is rendered and applied."""
        with patch(f"{MODULE}.infrastructure") as infrastructure:
            apply_ingress_manifest("test-llmclient.api.example.com")
        infrastructure.kubernetes.apply_manifest.assert_called_once()
        manifest = infrastructure.kubernetes.apply_manifest.call_args.args[0]
        self.assertIn("test-llmclient.api.example.com", manifest)
        self.assertNotIn("$domain", manifest)

    def test_a_custom_hosts_cluster_issuer(self):
        """A custom host's ingress names its custom domain's ClusterIssuer, which answers challenges in its zone."""
        with patch(f"{MODULE}.infrastructure") as infrastructure:
            apply_ingress_manifest("support.example.com", cluster_issuer="smarter-local-example.com")
        manifest = infrastructure.kubernetes.apply_manifest.call_args.args[0]
        self.assertIn("cert-manager.io/cluster-issuer: smarter-local-example.com", manifest)
        self.assertIn("secretName: support.example.com-tls", manifest)

    def test_cluster_issuer_is_the_dns_domain(self):
        """
        The ingress names the ClusterIssuer of the environment's API domain as it exists in DNS.

        Locally, environment_api_domain is api.localhost:9357, which has no ClusterIssuer, so
        certificates were never issued.
        """
        with (
            patch(f"{MODULE}.infrastructure") as infrastructure,
            patch(f"{MODULE}.smarter_settings") as settings,
        ):
            settings.platform_name = "smarter"
            settings.environment_namespace = "smarter-local"
            settings.environment_api_domain = "api.localhost:9357"
            settings.environment_api_dns_domain = "api.local.example.com"
            apply_ingress_manifest("test-llmclient.api.local.example.com")
        manifest = infrastructure.kubernetes.apply_manifest.call_args.args[0]
        self.assertIn("cert-manager.io/cluster-issuer: api.local.example.com", manifest)
        self.assertNotIn("localhost", manifest)
