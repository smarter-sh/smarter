"""
Test :mod:`smarter.apps.core.customdomain.tasks.register_custom_domain`.

The task is called directly, which runs it synchronously. The infrastructure services are mocked, and the tasks
it queues are patched, so nothing reaches the cloud or a worker.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tasks.register_custom_domain import (
    register_custom_domain,
)
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)

MODULE = "smarter.apps.core.customdomain.tasks.register_custom_domain"


class TestRegisterCustomDomain(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """Registering a custom domain requests no TLS certificate.

    Its other cases are in test_managepy_register_custom_domain.
    """

    infrastructure: MagicMock

    def setUp(self):
        super().setUp()
        self.domain_name = f"test-register-{self.hash_suffix}.example.com"
        self.addCleanup(CustomDomain.objects.filter(domain_name=self.domain_name).delete)
        self.infrastructure = MagicMock()
        self.infrastructure.dns.resolve_domain.side_effect = lambda name: name
        self.infrastructure.dns.get_or_create_zone.return_value = (MagicMock(id="Z0000000000REGISTER"), True)
        patchers = (
            patch(f"{MODULE}.is_taskable", return_value=True),
            patch(f"{MODULE}.infrastructure", self.infrastructure),
            patch(f"{MODULE}.get_cached_admin_user_for_account", return_value=self.admin_user),
            patch(f"{MODULE}.UserProfile.get_cached_object", return_value=self.user_profile),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def register(self):
        return register_custom_domain(self.account.pk, self.domain_name)

    def test_requests_no_certificate(self):
        """Each host on the domain gets its own certificate from the domain's ClusterIssuer: none for the domain."""
        self.register()
        self.infrastructure.certificates.get_or_create_certificate.assert_not_called()
        self.infrastructure.certificates.create_validation_records.assert_not_called()
