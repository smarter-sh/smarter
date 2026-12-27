"""
Test :mod:`smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api`, and what triggers it.

The task is called directly, which runs it synchronously, in this process. The infrastructure
services are mocked: no DNS record or ingress is created.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.cluster_issuer import cluster_issuer_name
from smarter.apps.core.customdomain.models import CustomDomain, CustomDomainDNS
from smarter.apps.core.customdomain.tasks.verify_custom_domain import (
    verify_custom_domain,
)
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.infrastructure.services.dns import DNSRecord, DNSZone
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import llmclient_deployed
from smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api import deploy_custom_api
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

MODULE = "smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api"
Status = CustomDomain.VerificationStatusChoices


class TestDeployCustomApi(TestAccountMixin, TestLLMClientQueuedTasksMixin, TestCustomDomainQueuedTasksMixin):
    """Test that a deployed llmclient with a verified custom domain is deployed on its custom host."""

    is_taskable: MagicMock
    infrastructure: MagicMock
    apply_ingress_manifest: MagicMock
    smarter_settings: MagicMock

    def setUp(self):
        super().setUp()
        self.domain_name = f"test-custom-api-{self.hash_suffix}.example.com".lower()
        self.custom_domain = CustomDomain.objects.create(
            user_profile=self.user_profile, domain_name=self.domain_name, aws_hosted_zone_id="ZCUSTOMAPI"
        )
        self.addCleanup(CustomDomain.objects.filter(pk=self.custom_domain.pk).delete)
        self.llmclient = LLMClient.objects.create(
            name=f"test_custom_api_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        # update(), rather than save(), which sends llmclient signals, and would queue real deployments.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True, custom_domain=self.custom_domain)

        settings = MagicMock(
            app_llmclient_tasks_create_dns_record=True, app_llmclient_tasks_create_ingress_manifest=True
        )
        infrastructure = MagicMock()
        # the platform's A record, of which each custom host's is a copy, is an alias of the load balancer on AWS.
        alias = {"DNSName": "balancer.elb.example.com.", "HostedZoneId": "ZBALANCER", "EvaluateTargetHealth": False}
        infrastructure.dns.create_domain_a_record.side_effect = lambda hostname, **kwargs: (
            DNSRecord(name=hostname, type="A", alias=alias),
            True,
        )
        for target, value in (
            ("is_taskable", MagicMock(return_value=True)),
            ("infrastructure", infrastructure),
            ("apply_ingress_manifest", MagicMock()),
            ("smarter_settings", settings),
        ):
            patcher = patch(f"{MODULE}.{target}", value)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)

    def verify(self):
        self.custom_domain.set_verification_status(Status.VERIFIED)

    def refreshed_llmclient(self) -> LLMClient:
        return LLMClient.objects.get(pk=self.llmclient.pk)

    # -------------------------------------------------------------------------
    # the task
    # -------------------------------------------------------------------------
    def test_deploy(self):
        """The custom host gets an A record in the custom domain's DNS zone, and an ingress."""
        self.verify()
        llmclient = self.refreshed_llmclient()
        custom_host = deploy_custom_api(self.llmclient.pk)
        self.assertEqual(custom_host, llmclient.custom_host)
        self.assertEqual(custom_host, f"{llmclient.rfc1034_compliant_name}.{self.domain_name}")
        self.infrastructure.dns.create_domain_a_record.assert_called_once_with(
            hostname=custom_host, api_host_domain=llmclient.base_api_domain, zone_id="ZCUSTOMAPI"
        )
        # its certificate comes from the custom domain's ClusterIssuer, which answers challenges in its zone.
        self.apply_ingress_manifest.assert_called_once_with(
            custom_host, cluster_issuer=cluster_issuer_name(self.domain_name)
        )

    def test_the_record_is_listed_with_the_custom_domain(self):
        """The custom host's A record is saved once, however often the llmclient is deployed."""
        self.verify()
        custom_host = deploy_custom_api(self.llmclient.pk)
        deploy_custom_api(self.llmclient.pk)
        record = CustomDomainDNS.objects.get(custom_domain=self.custom_domain)
        self.assertEqual((record.record_name, record.record_type), (custom_host, "A"))
        self.assertEqual(record.record_value, "balancer.elb.example.com")

    def test_custom_domain_not_verified(self):
        self.assertIsNone(deploy_custom_api(self.llmclient.pk))
        self.infrastructure.dns.create_domain_a_record.assert_not_called()
        self.apply_ingress_manifest.assert_not_called()

    def test_llmclient_not_deployed(self):
        self.verify()
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=False)
        self.assertIsNone(deploy_custom_api(self.llmclient.pk))
        self.apply_ingress_manifest.assert_not_called()

    def test_no_custom_domain(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(custom_domain=None)
        self.assertIsNone(deploy_custom_api(self.llmclient.pk))
        self.apply_ingress_manifest.assert_not_called()

    def test_unknown_llmclient(self):
        self.assertIsNone(deploy_custom_api(999999999))
        self.apply_ingress_manifest.assert_not_called()

    def test_settings_disable_dns_and_ingress(self):
        self.verify()
        self.smarter_settings.app_llmclient_tasks_create_dns_record = False
        self.smarter_settings.app_llmclient_tasks_create_ingress_manifest = False
        self.assertIsNotNone(deploy_custom_api(self.llmclient.pk))
        self.infrastructure.dns.create_domain_a_record.assert_not_called()
        self.apply_ingress_manifest.assert_not_called()

    # -------------------------------------------------------------------------
    # what triggers it
    # -------------------------------------------------------------------------
    def test_deployed_llmclient_with_verified_domain_is_deployed_on_its_custom_host(self):
        self.verify()
        llmclient_deployed.send(sender=self.__class__, llmclient=self.refreshed_llmclient())
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=self.llmclient.pk)

    def test_deployed_llmclient_without_verified_domain_is_not(self):
        llmclient_deployed.send(sender=self.__class__, llmclient=self.refreshed_llmclient())
        self.llmclient_tasks["deploy_custom_api"].delay.assert_not_called()

    def test_verified_domain_deploys_its_llmclient(self):
        """Once its custom domain is verified, the deployed llmclient that uses it is deployed on it."""
        verify_module = "smarter.apps.core.customdomain.tasks.verify_custom_domain"
        infrastructure = MagicMock()
        infrastructure.dns.get_zone_by_id.return_value = DNSZone(id="ZCUSTOMAPI", name=self.domain_name)
        with (
            patch(f"{verify_module}.is_taskable", return_value=True),
            patch(f"{verify_module}.infrastructure", infrastructure),
            patch(f"{verify_module}.AccountContact"),
            patch(f"{verify_module}._verification_blocker", return_value=None),
        ):
            self.assertTrue(verify_custom_domain("ZCUSTOMAPI"))
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=self.llmclient.pk)
