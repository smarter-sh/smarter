"""
Test :mod:`smarter.apps.frontoffice.llmclient.tasks.delete_custom_api`, and what queues it.

The task is called directly, which runs it synchronously, in this process. The infrastructure services are mocked: no
DNS record or ingress is deleted.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tasks.delete_custom_api import delete_custom_api
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

TASKS = "smarter.apps.frontoffice.llmclient.tasks"
ZONE_ID = "ZDELETECUSTOM"


class TestDeleteCustomApi(TestAccountMixin, TestLLMClientQueuedTasksMixin, TestCustomDomainQueuedTasksMixin):
    """Test that an LLMClient's custom host is deleted when the LLMClient loses it, and only then."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain("first")
        self.llmclient = LLMClient.objects.create(
            name=f"test_delete_custom_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        # update(), rather than save(), which would queue a deployment.
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=True, custom_domain=self.domain)
        self.llmclient = LLMClient.objects.get(pk=self.llmclient.pk)
        self.host = f"{self.llmclient.rfc1034_compliant_name}.{self.domain.domain_name}"

        self.infrastructure = MagicMock()
        self.infrastructure.dns.delete_record.return_value = True
        settings = MagicMock(
            app_llmclient_tasks_create_dns_record=True,
            app_llmclient_tasks_create_ingress_manifest=True,
            environment_namespace="smarter-tasks-test",
        )
        self.is_taskable = MagicMock(return_value=True)
        for target, value in (
            ("delete_custom_api.is_taskable", self.is_taskable),
            ("utils.infrastructure", self.infrastructure),
            ("utils.smarter_settings", settings),
        ):
            patcher = patch(f"{TASKS}.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def custom_domain(self, label: str) -> CustomDomain:
        """Return a verified custom domain, which is deleted after the test."""
        domain = CustomDomain.objects.create(
            user_profile=self.user_profile,
            domain_name=f"{label}-{self.hash_suffix}.example.com".lower(),
            aws_hosted_zone_id=ZONE_ID,
        )
        self.addCleanup(CustomDomain.objects.filter(pk=domain.pk).delete)
        CustomDomain.objects.filter(pk=domain.pk).update(
            verification_status=CustomDomain.VerificationStatusChoices.VERIFIED
        )
        domain.refresh_from_db()
        return domain

    def assert_queued(self, keep_ingress: bool = False) -> None:
        """Assert that the deletion of the LLMClient's original custom host was queued, once."""
        self.llmclient_tasks["delete_custom_api"].delay.assert_called_once_with(
            hostname=self.host, zone_id=ZONE_ID, keep_ingress=keep_ingress
        )

    # -------------------------------------------------------------------------
    # the task
    # -------------------------------------------------------------------------
    def test_delete(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(custom_domain=None)
        delete_custom_api(self.host, ZONE_ID)
        self.infrastructure.dns.delete_record.assert_called_once_with(ZONE_ID, self.host, "A")
        self.infrastructure.kubernetes.delete_ingress_resources.assert_called_once_with(
            hostname=self.host, namespace="smarter-tasks-test"
        )

    def test_keep_the_ingress(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(deployed=False)
        delete_custom_api(self.host, ZONE_ID, keep_ingress=True)
        self.infrastructure.dns.delete_record.assert_called_once()
        self.infrastructure.kubernetes.delete_ingress_resources.assert_not_called()

    def test_a_host_that_is_served_again_is_kept(self):
        """The task that was queued by an undeployment deletes nothing once the LLMClient is deployed again."""
        delete_custom_api(self.host, ZONE_ID)
        self.infrastructure.dns.delete_record.assert_not_called()
        self.infrastructure.kubernetes.delete_ingress_resources.assert_not_called()

    def test_not_taskable(self):
        LLMClient.objects.filter(pk=self.llmclient.pk).update(custom_domain=None)
        self.is_taskable.return_value = False
        delete_custom_api(self.host, ZONE_ID)
        self.infrastructure.dns.delete_record.assert_not_called()

    # -------------------------------------------------------------------------
    # what queues it
    # -------------------------------------------------------------------------
    def test_detach(self):
        self.llmclient.custom_domain = None
        self.llmclient.save(update_fields=["custom_domain"])
        self.assert_queued()
        self.llmclient_tasks["deploy_custom_api"].delay.assert_not_called()

    def test_another_domain(self):
        """The LLMClient is served on its new custom host, and no longer on the previous one."""
        self.llmclient.custom_domain = self.custom_domain("second")
        self.llmclient.save()
        self.assert_queued()
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=self.llmclient.pk)

    def test_rename(self):
        self.llmclient.name = f"test_renamed_custom_{self.hash_suffix}"
        self.llmclient.save()
        self.assert_queued()
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=self.llmclient.pk)

    def test_undeploy_keeps_the_ingress(self):
        """An undeployed LLMClient keeps its certificate, as on its default host, so that it can be deployed again."""
        self.llmclient.deployed = False
        self.llmclient.save()
        self.assert_queued(keep_ingress=True)

    def test_delete_the_llmclient(self):
        self.llmclient.delete()
        self.assert_queued()

    def test_other_changes_queue_nothing(self):
        self.llmclient.description = "changed"
        self.llmclient.save()
        self.llmclient.save(update_fields=["description"])
        self.llmclient_tasks["delete_custom_api"].delay.assert_not_called()
        self.llmclient_tasks["deploy_custom_api"].delay.assert_not_called()
