"""
Test :mod:`smarter.apps.core.customdomain.tasks.delete_cluster_issuer`, and the receiver that queues it.

The tests call the task directly, so it runs in this process. The function that deletes the ClusterIssuer is mocked, so
nothing reaches a cluster.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tasks.delete_cluster_issuer import (
    delete_cluster_issuer,
)
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)

MODULE = "smarter.apps.core.customdomain.tasks.delete_cluster_issuer"


class TestDeleteClusterIssuer(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """
    Test that deleting a custom domain deletes its cert-manager ClusterIssuer, which nothing else deletes.

    The class covers the task itself and the receiver that queues it when a registered CustomDomain is deleted. The
    function that deletes the issuer from the cluster is a mock, and the queued task is recorded, not sent.
    """

    is_taskable: MagicMock
    delete_cluster_issuer_of: MagicMock

    def setUp(self):
        super().setUp()
        self.domain_name = f"test-issuer-{self.hash_suffix}.example.com".lower()
        for target, value in (
            ("is_taskable", MagicMock(return_value=True)),
            ("delete_cluster_issuer_of", MagicMock(return_value=True)),
        ):
            patcher = patch(f"{MODULE}.{target}", value)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)

    # -------------------------------------------------------------------------
    # the task
    # -------------------------------------------------------------------------
    def test_delete(self):
        self.assertTrue(delete_cluster_issuer(self.domain_name))
        self.delete_cluster_issuer_of.assert_called_once_with(self.domain_name)

    def test_not_taskable(self):
        self.is_taskable.return_value = False
        self.assertFalse(delete_cluster_issuer(self.domain_name))
        self.delete_cluster_issuer_of.assert_not_called()

    def test_platform_without_issuers(self):
        with patch(f"{MODULE}.smarter_settings", MagicMock(app_customdomain_tasks_create_cluster_issuer=False)):
            self.assertFalse(delete_cluster_issuer(self.domain_name))
        self.delete_cluster_issuer_of.assert_not_called()

    def test_shared_issuer(self):
        """The issuer of a domain is kept while a clone needs it, and deleted with the last custom domain."""
        custom_domain = self.create_custom_domain("ZISSUER")
        clone = custom_domain.clone(new_name=f"clone_{self.hash_suffix}")
        self.addCleanup(CustomDomain.objects.filter(pk=clone.pk).delete)
        self.assertEqual(clone.aws_hosted_zone_id, "ZISSUER")

        clone.delete()
        self.assertFalse(delete_cluster_issuer(self.domain_name))
        self.delete_cluster_issuer_of.assert_not_called()

        custom_domain.delete()
        self.assertTrue(delete_cluster_issuer(self.domain_name))
        self.delete_cluster_issuer_of.assert_called_once_with(self.domain_name)

    def test_unregistered_domain_does_not_keep_the_issuer(self):
        self.create_custom_domain("")
        self.assertTrue(delete_cluster_issuer(self.domain_name))

    # -------------------------------------------------------------------------
    # what queues it
    # -------------------------------------------------------------------------
    def create_custom_domain(self, hosted_zone_id: str) -> CustomDomain:
        custom_domain = CustomDomain.objects.create(
            user_profile=self.user_profile, domain_name=self.domain_name, aws_hosted_zone_id=hosted_zone_id
        )
        self.addCleanup(CustomDomain.objects.filter(pk=custom_domain.pk).delete)
        return custom_domain

    def test_deleting_a_registered_domain_queues_it(self):
        self.create_custom_domain("ZISSUER").delete()
        self.assertEqual(self.customdomain_calls("delete_cluster_issuer"), [{"domain_name": self.domain_name}])

    def test_deleting_an_unregistered_domain_does_not(self):
        """A domain without a DNS zone was never delegated, so it has no issuer."""
        self.create_custom_domain("").delete()
        self.assertEqual(self.customdomain_calls("delete_cluster_issuer"), [])
