"""Test setting a Proxy's custom domain from the web console, :mod:`smarter.apps.backoffice.proxy.api.web.custom_domain`."""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.proxy.api.web.custom_domain import requested_custom_domain
from smarter.apps.backoffice.proxy.api.web.urls import ProxyApiWebReverseNames as Names
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.lib import json

from .base_classes import ProxyTestBase

PROXY_NAME = "test_web_custom_domain"


def custom_domain_url(proxy_id: int) -> str:
    """The url that sets a Proxy's custom domain."""
    return reverse(f"{Names.namespace}:{Names.custom_domain}", kwargs={"proxy_id": proxy_id})


class TestRequestedCustomDomain(ProxyTestBase):
    """Test reading the CustomDomain's name from a request's body."""

    def test_bodies(self):
        cases = [
            (b'{"customDomain": "llm_example"}', ("llm_example", "")),
            (b'{"customDomain": "  "}', (None, "")),
            (b'{"customDomain": null}', (None, "")),
            (b"not json", (None, "The body is not JSON.")),
            (b"{}", (None, "The body has no customDomain.")),
            (b"[]", (None, "The body has no customDomain.")),
            (b'{"customDomain": 3}', (None, "customDomain is a CustomDomain's name, or null.")),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                self.assertEqual(requested_custom_domain(body), expected)


class TestProxyCustomDomainApi(ProxyTestBase):
    """Test setting and removing a Proxy's custom domain, as its owner, through the web console's api."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain("llm.web-test.example.org")
        self.test_proxy = self.proxy(PROXY_NAME)
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)

    def post(self, body, proxy_id=None):
        url = custom_domain_url(proxy_id or self.test_proxy.pk)
        return self.client.post(url, data=json.dumps(body), content_type="application/json")

    def test_url(self):
        self.assertEqual(custom_domain_url(7), "/api/web/proxy/custom-domain/7/")

    def test_choices(self):
        """The owner may change the domain, and chooses among the account's CustomDomains."""
        response = self.client.get(custom_domain_url(self.test_proxy.pk))
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        answer = response.json()
        self.assertTrue(answer["canChange"])
        expected = {"id": self.domain.pk, "name": self.domain.name, "domainName": self.domain.domain_name}
        expected["verified"] = self.domain.is_verified
        self.assertIn(expected, answer["customDomains"])
        self.client.force_login(self.non_admin_user)
        answer = self.client.get(custom_domain_url(self.test_proxy.pk)).json()
        self.assertFalse(answer["canChange"])

    def test_set_and_remove(self):
        """Setting a domain serves the Proxy on its custom host, and removing it stops."""
        response = self.post({"customDomain": self.domain.name})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.test_proxy.refresh_from_db()
        custom_url = self.test_proxy.custom_url
        self.assertIsNotNone(custom_url)
        self.assertEqual(response.json()["customUrl"], custom_url)
        self.assertIn("//test-web-custom-domain.llm.web-test.example.org/", str(custom_url))
        self.assertEqual(self.test_proxy.custom_domain, self.domain)
        self.assertEqual(self.proxy_calls("deploy_custom_host"), [{"proxy_id": self.test_proxy.pk}])
        self.forget_proxy_tasks()
        response = self.post({"customDomain": None})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
        self.assertIsNone(response.json()["customUrl"])
        self.test_proxy.refresh_from_db()
        self.assertIsNone(self.test_proxy.custom_domain)
        expected = [{"hostname": "test-web-custom-domain.llm.web-test.example.org", "zone_id": "ZPROXYTEST"}]
        self.assertEqual(self.proxy_calls("delete_custom_host"), expected)

    def test_refused(self):
        """An invalid body is 400, an unknown domain 404, and a host that another Proxy has 400."""
        self.assertEqual(self.post({}).status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.post({"customDomain": "no_such_web_domain"}).status_code, HTTPStatus.NOT_FOUND)
        self.proxy("test-web-custom-domain", custom_domain=self.domain)
        response = self.post({"customDomain": self.domain.name})
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content)
        self.assertIn("already the custom host", response.json()["error"])
        self.test_proxy.refresh_from_db()
        self.assertIsNone(self.test_proxy.custom_domain)

    def test_only_the_owner(self):
        """A Proxy that the user doesn't own, e.g. a built-in one, is not found: they clone it first."""
        self.client.force_login(self.non_admin_user)
        response = self.post({"customDomain": self.domain.name})
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, response.content)
        self.assertIn("Clone", response.json()["error"])
        self.assertEqual(self.post({"customDomain": None}, proxy_id=999999999).status_code, HTTPStatus.NOT_FOUND)
        self.assertIsNone(Proxy.objects.get(pk=self.test_proxy.pk).custom_domain)
