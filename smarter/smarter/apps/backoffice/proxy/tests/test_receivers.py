"""Test :mod:`smarter.apps.backoffice.proxy.receivers`, which log each proxied request once, and serve Proxies on their custom hosts."""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

from smarter.apps.backoffice.proxy import receivers
from smarter.apps.backoffice.proxy.hosts import get_proxy_id_by_host
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.signals import custom_domain_verified
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import ProxyTestBase, verify_custom_domain

DOMAIN = "llm.receivers-test.example.org"
HOST = f"test-receivers.{DOMAIN}"


class TestProxyReceivers(SmarterTestBase):
    """Test the proxy request receivers."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)
        self.proxy = MagicMock()
        self.proxy.name = "weather"

    def test_completed_is_logged_at_info(self):
        receivers.log_proxy_request_completed(
            sender=None,
            proxy=self.proxy,
            user_profile="pk=1",
            method="GET",
            path="/forecast",
            status=200,
            usage={"tokens": 3},
            elapsed=0.25,
        )
        self.assertIn("Proxy weather: GET /forecast -> 200 in 0.25s", self.capture.text(logging.INFO))

    def test_refused_is_logged_at_warning_with_its_code(self):
        error = SimpleNamespace(code="budget_exceeded")
        receivers.log_proxy_request_failed(
            sender=None, proxy=self.proxy, user_profile="pk=1", method="POST", path="/x", error=error, elapsed=0.1
        )
        warning = self.capture.text(logging.WARNING)
        self.assertIn("Proxy weather: POST /x refused for pk=1: budget_exceeded", warning)


class TestProxyCustomHostReceivers(ProxyTestBase):
    """Saving, renaming and deleting a Proxy, and verifying its domain, serve it on its custom host, or stop."""

    def setUp(self):
        super().setUp()
        self.domain = self.custom_domain(DOMAIN)

    def deployed(self) -> list:
        return self.proxy_calls("deploy_custom_host")

    def deleted(self) -> list:
        return self.proxy_calls("delete_custom_host")

    def test_created_with_a_verified_domain(self):
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.assertEqual(self.deployed(), [{"proxy_id": proxy.pk}])
        self.assertEqual(self.deleted(), [])

    def test_unchanged_host_queues_nothing(self):
        """Saving a Proxy whose custom host didn't change, e.g. its timeout, touches no infrastructure."""
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.forget_proxy_tasks()
        proxy.timeout = 30
        proxy.save()
        self.assertEqual((self.deployed(), self.deleted()), ([], []))

    def test_renamed(self):
        """A renamed Proxy moves to its new host."""
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.forget_proxy_tasks()
        proxy.name = "test_receivers_renamed"
        proxy.save()
        self.assertEqual(self.deleted(), [{"hostname": HOST, "zone_id": "ZPROXYTEST"}])
        self.assertEqual(self.deployed(), [{"proxy_id": proxy.pk}])

    def test_domain_removed(self):
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.forget_proxy_tasks()
        proxy.custom_domain = None
        proxy.save()
        self.assertEqual(self.deleted(), [{"hostname": HOST, "zone_id": "ZPROXYTEST"}])
        self.assertEqual(self.deployed(), [])

    def test_deleted(self):
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.forget_proxy_tasks()
        Proxy.objects.filter(pk=proxy.pk).delete()
        self.assertEqual(self.deleted(), [{"hostname": HOST, "zone_id": "ZPROXYTEST"}])

    def test_deleted_without_a_custom_host(self):
        proxy = self.proxy("test_receivers_plain")
        Proxy.objects.filter(pk=proxy.pk).delete()
        self.assertEqual(self.deleted(), [])

    def test_domain_verified(self):
        """Once its domain is verified, each of its Proxies is deployed on its custom host."""
        domain = self.custom_domain("llm.receivers-later.example.org", verified=False)
        proxy = self.proxy("test_receivers", custom_domain=domain)
        self.assertEqual(self.deployed(), [])
        verify_custom_domain(domain)
        custom_domain_verified.send(sender=self.__class__, custom_domain_id=domain.pk)
        self.assertEqual(self.deployed(), [{"proxy_id": proxy.pk}])

    def test_status_change_forgets_the_hosts(self):
        """A domain that is no longer verified stops answering its Proxies' hosts at once."""
        proxy = self.proxy("test_receivers", custom_domain=self.domain)
        self.assertEqual(get_proxy_id_by_host(HOST), proxy.pk)
        self.domain.set_verification_status(CustomDomain.VerificationStatusChoices.FAILED, "test")
        self.assertIsNone(get_proxy_id_by_host(HOST))


class TestProxyScopedKeyReceivers(ProxyTestBase):
    """Test that deleting a Proxy deletes the API keys that may call only it."""

    def test_deleting_a_proxy_deletes_its_scoped_keys(self):
        proxy = self.proxy("test_receivers_scoped_keys")
        self.api_key(resource_scope=proxy.record_locator)
        self.api_key()
        scoped = SmarterAuthToken.objects.filter(resource_scope=proxy.record_locator)
        self.assertEqual(scoped.count(), 1)
        user_keys = SmarterAuthToken.objects.filter(user_profile=self.staff_user_profile)
        before = user_keys.count()
        proxy.delete()
        self.assertEqual(scoped.count(), 0)
        self.assertEqual(user_keys.count(), before - 1)
