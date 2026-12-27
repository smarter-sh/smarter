"""
Test the registration of a domain, :mod:`smarter.apps.core.customdomain.tasks.register_custom_domain`.

The tests call the task directly, so it runs in this process. The infrastructure services are mocked, so no DNS zone is
created, and the verification that the task queues is recorded, not sent.
"""

from unittest.mock import MagicMock, patch

from smarter.apps.core.account.models import Account, User
from smarter.apps.core.account.tests.factories import admin_user_factory
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.exceptions import CustomDomainExistsError
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tasks.register_custom_domain import (
    register_custom_domain,
)
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.infrastructure.services.dns import DNSZone

MODULE = "smarter.apps.core.customdomain.tasks.register_custom_domain"
Status = CustomDomain.VerificationStatusChoices


class TestRegisterCustomDomain(TestAccountMixin, TestCustomDomainQueuedTasksMixin):
    """
    Test that registering a custom domain creates its DNS zone and queues its verification.

    A domain can be new, applied earlier with a manifest, or already registered, in which case it is verified again
    unless it is already verified. A domain that another account registered is refused. :meth:`setUp` replaces the
    task's infrastructure services with a mock whose DNS service returns a fixed zone, and the queued tasks are
    recorded, not sent.
    """

    is_taskable: MagicMock
    infrastructure: MagicMock

    def setUp(self):
        super().setUp()
        self.domain_name = f"test-register-{self.hash_suffix}.example.com".lower()
        self.addCleanup(CustomDomain.objects.filter(domain_name=self.domain_name).delete)

        infrastructure = MagicMock()
        infrastructure.dns.resolve_domain.side_effect = lambda domain: domain
        infrastructure.dns.get_or_create_zone.return_value = (DNSZone(id="ZREGISTERED", name=self.domain_name), True)
        for target, value in (
            ("is_taskable", MagicMock(return_value=True)),
            ("infrastructure", infrastructure),
        ):
            patcher = patch(f"{MODULE}.{target}", value)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)

    def test_register_new_domain(self):
        """A new domain gets a DNS zone, and its verification starts."""
        self.assertTrue(register_custom_domain(account_id=self.account.id, domain_name=self.domain_name))
        custom_domain = CustomDomain.objects.get(domain_name=self.domain_name)
        self.assertEqual(custom_domain.aws_hosted_zone_id, "ZREGISTERED")
        self.assertEqual(custom_domain.user_profile.account, self.account)
        self.assertEqual(custom_domain.verification_status, Status.VERIFYING)
        verifications = self.customdomain_calls("verify_custom_domain")
        self.assertEqual(len(verifications), 1)
        self.assertEqual(verifications[0]["hosted_zone_id"], "ZREGISTERED")

    def test_register_applied_domain(self):
        """A domain that was applied with ``smarter apply`` keeps its owner, and gets a DNS zone and a verification."""
        applied = CustomDomain.objects.create(
            name="applied_domain", user_profile=self.non_admin_user_profile, domain_name=self.domain_name
        )
        register_custom_domain(account_id=self.account.id, domain_name=self.domain_name)
        self.assertEqual(CustomDomain.objects.filter(domain_name=self.domain_name).count(), 1)
        applied.refresh_from_db()
        self.assertEqual(applied.aws_hosted_zone_id, "ZREGISTERED")
        self.assertEqual(applied.user_profile, self.non_admin_user_profile)
        verifications = self.customdomain_calls("verify_custom_domain")
        self.assertEqual(len(verifications), 1)
        self.assertEqual(verifications[0]["hosted_zone_id"], "ZREGISTERED")

    def test_registered_domain_is_verified_again(self):
        """A domain that has a DNS zone, but isn't verified, keeps the zone and is verified again."""
        CustomDomain.objects.create(
            user_profile=self.user_profile, domain_name=self.domain_name, aws_hosted_zone_id="ZEXISTING"
        )
        self.assertTrue(register_custom_domain(account_id=self.account.id, domain_name=self.domain_name))
        self.infrastructure.dns.get_or_create_zone.assert_not_called()
        verifications = self.customdomain_calls("verify_custom_domain")
        self.assertEqual(len(verifications), 1)
        self.assertEqual(verifications[0]["hosted_zone_id"], "ZEXISTING")
        self.assertEqual(CustomDomain.objects.get(domain_name=self.domain_name).verification_status, Status.VERIFYING)

    def test_verified_domain_is_not_verified_again(self):
        custom_domain = CustomDomain.objects.create(
            user_profile=self.user_profile, domain_name=self.domain_name, aws_hosted_zone_id="ZEXISTING"
        )
        custom_domain.set_verification_status(Status.VERIFIED)
        register_custom_domain(account_id=self.account.id, domain_name=self.domain_name)
        self.assertEqual(self.customdomain_calls("verify_custom_domain"), [])
        self.assertEqual(CustomDomain.objects.get(domain_name=self.domain_name).verification_status, Status.VERIFIED)

    def test_not_taskable(self):
        """If the infrastructure services are unavailable, the task returns False and registers nothing."""
        self.is_taskable.return_value = False
        self.assertFalse(register_custom_domain(account_id=self.account.id, domain_name=self.domain_name))
        self.assertFalse(CustomDomain.objects.filter(domain_name=self.domain_name).exists())

    def test_domain_registered_by_another_account(self):
        """A domain that another account registered cannot be registered."""
        other_user, other_account, other_user_profile = admin_user_factory()
        # delete the other account's objects directly: factory_account_teardown() would also
        # sweep this class's own test account.
        self.addCleanup(User.objects.filter(pk=other_user.pk).delete)
        self.addCleanup(Account.objects.filter(pk=other_account.pk).delete)
        CustomDomain.objects.create(
            user_profile=other_user_profile, domain_name=self.domain_name, aws_hosted_zone_id="ZOTHER"
        )
        with self.assertRaises(CustomDomainExistsError):
            register_custom_domain(account_id=self.account.id, domain_name=self.domain_name)
        self.infrastructure.dns.get_or_create_zone.assert_not_called()
        self.assertEqual(self.customdomain_calls("verify_custom_domain"), [])
