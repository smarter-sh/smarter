"""Test the rules of a Proxy's custom domain, :mod:`smarter.apps.backoffice.proxy.custom_domains`."""

from smarter.apps.backoffice.proxy.custom_domains import (
    ProxyCustomDomainError,
    ProxyCustomDomainNotFoundError,
    available_custom_domains,
    check_custom_host_is_free,
    resolve_custom_domain,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.tests.factories import admin_user_factory
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .base_classes import ProxyTestBase


class TestProxyCustomDomains(ProxyTestBase):
    """Test resolving a Proxy's custom domain by name, and refusing a host that another resource has."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain("llm.rules-test.example.org")

    def test_resolve_by_name(self):
        """No name is no domain; a name is the account's CustomDomain of that name."""
        self.assertIsNone(resolve_custom_domain(None, self.user_profile))
        self.assertIsNone(resolve_custom_domain("", self.user_profile))
        self.assertEqual(resolve_custom_domain(self.domain.name, self.user_profile), self.domain)

    def test_resolve_a_colleagues_domain(self):
        """A CustomDomain of another user of the same account may be used."""
        self.assertEqual(resolve_custom_domain(self.domain.name, self.staff_user_profile), self.domain)

    def test_unknown_or_other_accounts_domain(self):
        """A name that isn't one of the account's CustomDomains is not found."""
        _, other_account, other_user_profile = admin_user_factory()
        self.addCleanup(other_account.delete)
        other = self.custom_domain("llm.rules-other.example.org", user_profile=other_user_profile)
        for name in ("no_such_rules_domain", other.name):
            with self.subTest(name=name):
                with self.assertRaises(ProxyCustomDomainNotFoundError):
                    resolve_custom_domain(name, self.user_profile)

    def test_available_custom_domains(self):
        """The account's CustomDomains, one per name, the user's own first; never another account's."""
        _, other_account, other_user_profile = admin_user_factory()
        self.addCleanup(other_account.delete)
        self.custom_domain("llm.rules-other.example.org", user_profile=other_user_profile)
        colleagues = self.custom_domain("llm.rules-colleague.example.org", user_profile=self.staff_user_profile)
        available = available_custom_domains(self.user_profile)
        self.assertIn(self.domain, available)
        self.assertIn(colleagues, available)
        for custom_domain in available:
            self.assertEqual(custom_domain.user_profile.account, self.account)
        names = [custom_domain.name for custom_domain in available]
        self.assertEqual(len(names), len(set(names)))

    def test_available_prefers_the_users_own(self):
        """Of two CustomDomains of the same name, the user's own is the one listed."""
        twin = self.custom_domain("llm.rules-twin.example.org", user_profile=self.staff_user_profile)
        twin.name = self.domain.name
        twin.save()
        available = available_custom_domains(self.user_profile)
        self.assertIn(self.domain, available)
        self.assertNotIn(twin, available)
        self.assertIn(twin, available_custom_domains(self.staff_user_profile))

    def test_host_is_free(self):
        """A Proxy without a domain, or alone on its host, passes."""
        proxy = self.proxy("test_rules_alone")
        check_custom_host_is_free(proxy)
        proxy.custom_domain = self.domain
        check_custom_host_is_free(proxy)

    def test_host_taken(self):
        """A host that another Proxy, or an LLMClient, of the same name has is refused."""
        self.proxy("test-rules-taken", custom_domain=self.domain)
        proxy = Proxy(name="test_rules_taken", user_profile=self.user_profile, custom_domain=self.domain)
        with self.assertRaisesRegex(ProxyCustomDomainError, "custom host of the Proxy"):
            check_custom_host_is_free(proxy)
        llmclient = LLMClient.objects.create(
            user_profile=self.user_profile, name="test_rules_client", description="test", custom_domain=self.domain
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        proxy = Proxy(name="test-rules-client", user_profile=self.user_profile, custom_domain=self.domain)
        with self.assertRaisesRegex(ProxyCustomDomainError, "custom host of the LLMClient"):
            check_custom_host_is_free(proxy)
