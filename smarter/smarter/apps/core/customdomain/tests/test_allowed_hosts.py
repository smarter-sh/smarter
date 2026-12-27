"""Test :mod:`smarter.apps.core.customdomain.allowed_hosts`, Django's ``ALLOWED_HOSTS`` with the verified custom domains."""

from unittest.mock import patch

from django.conf import settings
from django.http.request import validate_host

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.allowed_hosts import (
    SmarterAllowedHosts,
    verified_custom_domain_patterns,
)
from smarter.apps.core.customdomain.models import (
    CustomDomain,
    get_cached_verified_domains,
)

DOMAIN = "llm.allowed-hosts-test.example.org"


class TestSmarterAllowedHosts(TestAccountMixin):
    """
    Test that Django accepts requests for the hosts of a verified custom domain, and for no other added host.

    Django refuses a request whose host isn't in ``ALLOWED_HOSTS``. SmarterAllowedHosts extends the platform's own hosts
    with every host of a verified custom domain, so an owner's domain works without a change of the settings. A domain's
    hosts are accepted once it is verified, and refused as soon as it is deleted. If the domains can't be read, only the
    platform's own hosts are accepted.

    :meth:`setUp` creates a real CustomDomain, and :meth:`verify` sets its status. Only the lookups that must fail are
    patched.
    """

    def setUp(self):
        super().setUp()
        self.custom_domain = CustomDomain.objects.create(user_profile=self.user_profile, domain_name=DOMAIN)
        self.addCleanup(get_cached_verified_domains.invalidate)
        self.addCleanup(CustomDomain.objects.filter(pk=self.custom_domain.pk).delete)

    def verify(self):
        self.custom_domain.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFIED)

    def test_settings_use_it(self):
        self.assertIsInstance(settings.ALLOWED_HOSTS, SmarterAllowedHosts)

    def test_verified_domain(self):
        hosts = SmarterAllowedHosts(["platform.example.org"])
        self.assertFalse(validate_host(f"openai.{DOMAIN}", hosts))
        self.verify()
        self.assertIn(f".{DOMAIN}", verified_custom_domain_patterns())
        self.assertTrue(validate_host(f"openai.{DOMAIN}", hosts))
        self.assertTrue(validate_host("platform.example.org", hosts))
        self.assertFalse(validate_host("evil.example.net", hosts))
        # the list itself is only the platform's hosts.
        self.assertEqual(len(hosts), 1)

    def test_deleted_domain(self):
        """A deleted domain's hosts are refused immediately."""
        self.verify()
        self.assertIn(f".{DOMAIN}", verified_custom_domain_patterns())
        CustomDomain.objects.filter(pk=self.custom_domain.pk).delete()
        self.assertNotIn(f".{DOMAIN}", verified_custom_domain_patterns())

    def test_unreadable_domains(self):
        """If the domains can't be read, e.g. before the database is migrated, only the platform's hosts pass."""
        with patch(
            "smarter.apps.core.customdomain.models.get_cached_verified_domains", side_effect=RuntimeError("no table")
        ):
            self.assertEqual(verified_custom_domain_patterns(), [])

    def test_apps_not_ready(self):
        with patch("smarter.apps.core.customdomain.allowed_hosts.apps") as apps:
            apps.ready = False
            self.assertEqual(verified_custom_domain_patterns(), [])
