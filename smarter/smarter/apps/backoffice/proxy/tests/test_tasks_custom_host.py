"""
Test :mod:`smarter.apps.backoffice.proxy.tasks.custom_host`.

The tasks are called directly, which runs them in this process. The infrastructure services are mocked: no DNS
record or ingress is created.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.proxy.tasks.custom_host import (
    delete_custom_host,
    deploy_custom_host,
)
from smarter.apps.core.customdomain.cluster_issuer import cluster_issuer_name
from smarter.apps.core.customdomain.models import CustomDomainDNS
from smarter.apps.core.infrastructure.services.dns import DNSRecord

from .base_classes import ProxyTestBase

MODULE = "smarter.apps.backoffice.proxy.tasks.custom_host"
DOMAIN = "llm.tasks-test.example.org"
HOST = f"test-tasks.{DOMAIN}"


class TestCustomHostTasks(ProxyTestBase):
    """Deploy_custom_host creates a custom host's A record and ingress; delete_custom_host deletes them."""

    is_taskable: MagicMock
    infrastructure: MagicMock
    apply_ingress_manifest: MagicMock

    def setUp(self):
        super().setUp()
        settings = MagicMock(
            app_llmclient_tasks_create_dns_record=True,
            app_llmclient_tasks_create_ingress_manifest=True,
            environment_api_domain="api.tasks-test.example.org",
            environment_namespace="smarter-tasks-test",
        )
        infrastructure = MagicMock()
        infrastructure.dns.create_domain_a_record.return_value = (
            DNSRecord(name=HOST, type="A", ttl=300, values=["192.0.2.1", "192.0.2.2"]),
            True,
        )
        infrastructure.dns.delete_record.return_value = True
        infrastructure.kubernetes.delete_ingress_resources.return_value = (True, True, True)
        for target, value in (
            ("is_taskable", MagicMock(return_value=True)),
            ("infrastructure", infrastructure),
            ("apply_ingress_manifest", MagicMock()),
            ("smarter_settings", settings),
        ):
            patcher = patch(f"{MODULE}.{target}", value)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)
        # the deletion is the llmclient app's delete_custom_host_resources().
        for target, value in (("infrastructure", infrastructure), ("smarter_settings", settings)):
            patcher = patch(f"smarter.apps.frontoffice.llmclient.tasks.utils.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.domain = self.custom_domain(DOMAIN)

    def test_deploy(self):
        """The custom host gets an A record in its domain's zone, and an ingress with its domain's ClusterIssuer."""
        proxy = self.proxy("test_tasks", custom_domain=self.domain)
        self.assertEqual(deploy_custom_host(proxy.pk), HOST)
        self.infrastructure.dns.create_domain_a_record.assert_called_once_with(
            hostname=HOST, api_host_domain="api.tasks-test.example.org", zone_id="ZPROXYTEST"
        )
        self.apply_ingress_manifest.assert_called_once_with(HOST, cluster_issuer=cluster_issuer_name(DOMAIN))

    def test_the_record_is_listed_with_the_custom_domain(self):
        """The custom host's A record is saved when the Proxy is served there, and its row is deleted with it."""
        records = CustomDomainDNS.objects.filter(custom_domain=self.domain)
        proxy = self.proxy("test_tasks", custom_domain=self.domain)
        deploy_custom_host(proxy.pk)
        record = records.get()
        self.assertEqual((record.record_name, record.record_type, record.record_ttl), (HOST, "A", 300))
        self.assertEqual(record.record_value, "192.0.2.1,192.0.2.2")
        delete_custom_host(HOST, "ZPROXYTEST")
        self.assertFalse(records.exists())

    def test_deploy_without_a_verified_domain(self):
        domain = self.custom_domain("llm.tasks-unverified.example.org", verified=False)
        for proxy in (self.proxy("test_tasks_none"), self.proxy("test_tasks_unverified", custom_domain=domain)):
            with self.subTest(proxy=proxy.name):
                self.assertIsNone(deploy_custom_host(proxy.pk))
        self.infrastructure.dns.create_domain_a_record.assert_not_called()
        self.apply_ingress_manifest.assert_not_called()

    def test_deploy_missing_proxy(self):
        self.assertIsNone(deploy_custom_host(0))

    def test_not_taskable(self):
        """Without a ready cloud provider, e.g. locally, the tasks do nothing."""
        proxy = self.proxy("test_tasks", custom_domain=self.domain)
        self.is_taskable.return_value = False
        self.assertIsNone(deploy_custom_host(proxy.pk))
        delete_custom_host(HOST, "ZPROXYTEST")
        self.infrastructure.dns.create_domain_a_record.assert_not_called()
        self.infrastructure.dns.delete_record.assert_not_called()

    def test_delete(self):
        delete_custom_host(HOST, "ZPROXYTEST")
        self.infrastructure.dns.delete_record.assert_called_once_with("ZPROXYTEST", HOST, "A")
        self.infrastructure.kubernetes.delete_ingress_resources.assert_called_once_with(
            hostname=HOST, namespace="smarter-tasks-test"
        )

    def test_delete_what_is_already_gone(self):
        """A record that is already gone is not an error, and a domain without a zone has no record."""
        self.infrastructure.dns.delete_record.return_value = False
        delete_custom_host(HOST, "ZPROXYTEST")
        delete_custom_host(HOST, "")
        self.assertEqual(self.infrastructure.dns.delete_record.call_count, 1)
        self.assertEqual(self.infrastructure.kubernetes.delete_ingress_resources.call_count, 2)
