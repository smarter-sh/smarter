"""Test :mod:`smarter.apps.backoffice.proxy.hosts`, which resolves a Proxy's custom host."""

from smarter.apps.backoffice.proxy.hosts import (
    get_proxy_id_by_host,
    invalidate_cached_proxy_by_host,
    normalize_host,
    split_custom_host,
)
from smarter.apps.backoffice.proxy.models import Proxy

from .base_classes import ProxyTestBase

DOMAIN = "llm.hosts-test.example.org"


class TestProxyHosts(ProxyTestBase):
    """A host resolves to the Proxy whose custom host it is, once its domain is verified."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain(DOMAIN)

    def test_normalize_host(self):
        self.assertEqual(normalize_host("OpenAI.LLM.example.org:443"), "openai.llm.example.org")
        self.assertEqual(normalize_host("openai.llm.example.org."), "openai.llm.example.org")
        self.assertEqual(normalize_host(None), "")

    def test_split_custom_host(self):
        self.assertEqual(split_custom_host(f"openai.{DOMAIN}"), ("openai", DOMAIN))
        self.assertIsNone(split_custom_host(f"a.openai.{DOMAIN}"))
        self.assertIsNone(split_custom_host("openai.example.net"))
        self.assertIsNone(split_custom_host("localhost"))

    def test_resolves_the_proxy(self):
        """The host's first label is the Proxy's name, made RFC 1034 compliant."""
        proxy = self.proxy("test_hosts_proxy", custom_domain=self.domain)
        self.assertEqual(get_proxy_id_by_host(f"test-hosts-proxy.{DOMAIN}:443"), proxy.pk)
        self.assertIsNone(get_proxy_id_by_host(f"test-other.{DOMAIN}"))
        self.assertIsNone(get_proxy_id_by_host("testserver"))
        self.assertIsNone(get_proxy_id_by_host(""))

    def test_unverified_domain(self):
        """A Proxy of a domain that is not verified has no custom host."""
        domain = self.custom_domain("llm.hosts-unverified.example.org", verified=False)
        self.proxy("test_hosts_unverified", custom_domain=domain)
        self.assertIsNone(get_proxy_id_by_host("test-hosts-unverified.llm.hosts-unverified.example.org"))

    def test_a_new_proxy_resolves_at_once(self):
        """A host that resolved to nothing resolves as soon as a Proxy has it: saving the Proxy forgets the answer."""
        host = f"test-hosts-later.{DOMAIN}"
        self.assertIsNone(get_proxy_id_by_host(host))
        proxy = self.proxy("test_hosts_later", custom_domain=self.domain)
        self.assertEqual(get_proxy_id_by_host(host), proxy.pk)
        Proxy.objects.filter(pk=proxy.pk).delete()
        self.assertIsNone(get_proxy_id_by_host(host))

    def test_invalidate_nothing(self):
        """Invalidating an empty host does nothing."""
        invalidate_cached_proxy_by_host(None)
        invalidate_cached_proxy_by_host("")
