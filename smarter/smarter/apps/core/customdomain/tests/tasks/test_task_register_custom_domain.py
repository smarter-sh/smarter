"""
Test that :mod:`smarter.apps.core.customdomain.tasks.register_custom_domain` requests no TLS certificate.

The tests call the task directly, so it runs in this process. The infrastructure services are mocked, and the tasks that
it queues are recorded, so nothing reaches the cloud or a worker.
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
    """
    Test that registering a custom domain requests no TLS certificate.

    The domain's ClusterIssuer issues a certificate for each host on the domain, so the domain itself needs none. The
    infrastructure services are a mock. The task's other cases are in ``test_managepy_register_custom_domain``.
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
        """Registering a domain requests no certificate and creates no validation records."""
        self.register()
        self.infrastructure.certificates.get_or_create_certificate.assert_not_called()
        self.infrastructure.certificates.create_validation_records.assert_not_called()
