"""Test :class:`smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware` on a deployed LLMClient's host."""

from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, override_settings

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.middleware.security import (
    SmarterSecurityMiddleware,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib.django.validators import SmarterValidator

MODULE = "smarter.apps.frontoffice.llmclient.middleware.security"


class TestSmarterSecurityMiddleware(TestAccountMixin):
    """
    Test which paths of a deployed LLMClient's host the middleware lets through.

    The host is not in ``allowed_hosts`` and not a local host, as in production, so a request passes
    only if it resolves to an LLMClient.
    """

    def setUp(self):
        super().setUp()
        # request.get_host() accepts the deployed host, as it does in production.
        allowed_hosts = override_settings(ALLOWED_HOSTS=["*"])
        allowed_hosts.enable()
        self.addCleanup(allowed_hosts.disable)
        self.llmclient = LLMClient.objects.create(
            name=f"security_middleware_{self.hash_suffix}", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=self.llmclient.pk).delete)
        self.host = (
            f"{self.llmclient.rfc1034_compliant_name}.{self.account.account_number}."
            f"{smarter_settings.environment_api_domain}"
        )
        self.middleware = SmarterSecurityMiddleware(lambda request: HttpResponse("ok"))

        settings_mock = MagicMock()
        settings_mock.allowed_hosts = []
        settings_mock.internal_ip_prefixes = []
        validator_mock = MagicMock()
        validator_mock.LOCAL_HOSTS = []
        patchers = (
            patch(f"{MODULE}.waffle.switch_is_active", return_value=True),
            patch(f"{MODULE}.smarter_settings", settings_mock),
            patch(f"{MODULE}.SmarterValidator", validator_mock),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def process(self, path: str, ip: str = "127.0.0.1"):
        request = RequestFactory().get(path, HTTP_HOST=self.host, REMOTE_ADDR=ip)
        request.user = AnonymousUser()
        return self.middleware.process_request(request)

    def rejected(self, path: str, ip: str) -> HttpResponse:
        """Return the response to a request that the middleware must answer itself, a 400 or a 429."""
        response = self.process(path, ip=ip)
        assert response is not None
        return response

    def public_ip(self, last_octet: int) -> str:
        """Return a public ip, whose probe count, strikes and hold are deleted before and after the test."""
        ip = f"8.8.4.{last_octet}"
        probe_throttle = self.middleware.probe_throttle
        keys = [
            probe_throttle.get_throttle_key(ip),
            probe_throttle.get_network_throttle_key(ip),
            probe_throttle.get_strikes_key(ip),
            probe_throttle.get_hold_key(ip),
            self.middleware.rejected_host_throttle.get_rejected_host_key(ip),
            self.middleware.rejected_host_throttle.get_throttle_key(ip),
        ]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)
        return ip

    def test_local_hosts(self):
        """The local hosts and their subdomains are local.

        Another ip address that ends in .1 isn't (it was once).
        """
        with patch(f"{MODULE}.SmarterValidator", SmarterValidator):
            for host in ("localhost", "localhost:9357", "127.0.0.1:9357", "example.3141-5926-5359.api.localhost:9357"):
                with self.subTest(host=host):
                    self.assertTrue(self.middleware._is_local_host(host))
            for host in ("8.8.4.1", "203.0.113.1:443", "notlocalhost", "localhost.example.com"):
                with self.subTest(host=host):
                    self.assertFalse(self.middleware._is_local_host(host))

    def test_the_deployed_hosts_paths_pass(self):
        """
        The endpoints page and its message catalog pass (issue #962).

        The page at ``/`` requests ``/jsi18n/`` from the same host, which used to receive 400.
        """
        for path in ("/", "/config/", "/prompt/", "/feedback/", "/transcription/", "/attachments/", "/jsi18n/"):
            with self.subTest(path=path):
                self.assertIsNone(self.process(path))

    def test_other_paths_are_rejected(self):
        """A path that the host doesn't serve, e.g. a scanner's, receives 400."""
        for path in ("/wp-json/", "/jsi18n/extra/"):
            with self.subTest(path=path), self.assertLogs(MODULE, level="WARNING"):
                response = self.rejected(path, ip="127.0.0.1")
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_sensitive_probes_of_a_rejected_host_are_throttled(self):
        """
        A scanner probing the host for sensitive files is throttled, as on the platform's own hosts.

        The rejected probes used to count toward no throttle, so a scanner could send hundreds.
        """
        ip = self.public_ip(10)
        limit = self.middleware.probe_throttle.THROTTLE_LIMIT
        for _ in range(limit):
            with self.assertLogs(MODULE, level="WARNING"):
                response = self.rejected("/.env", ip=ip)
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

        # throttled: the next sensitive path gets the 429.
        response = self.rejected("/wp-json/", ip=ip)
        self.assertEqual(response.status_code, HTTPStatus.TOO_MANY_REQUESTS)
        self.assertEqual(response["Retry-After"], str(self.middleware.probe_throttle.THROTTLE_TIMEOUT))

        # a path that isn't sensitive gets the host's ordinary 400, not the 429 (issue #1280).
        with self.assertLogs(MODULE, level="WARNING"):
            response = self.rejected("/no-such-page/", ip=ip)
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_every_rejected_path_is_throttled(self):
        """
        Any path of a rejected host counts toward a limit of 25, after which the client gets a 403 (issue #1311).

        Only for hosts that Smarter doesn't serve: the same address's requests for a host that it serves pass, and
        its count of ordinary 404s is untouched, because many real users share one address (issue #1280).
        """
        ip = self.public_ip(11)
        throttle = self.middleware.rejected_host_throttle
        for _ in range(throttle.THROTTLE_LIMIT):
            with self.assertLogs(MODULE, level="WARNING"):
                response = self.rejected("/jsi18n/extra/", ip=ip)
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

        response = self.rejected("/jsi18n/extra/", ip=ip)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.assertIsNone(self.process("/", ip=ip))
        self.assertIsNone(cache.get(throttle.get_throttle_key(ip)))

    def test_rejected_paths_are_not_counted_without_a_client_or_the_switch(self):
        """A private address, a health check's path, or the switch off, counts nothing."""
        ip = self.public_ip(12)
        throttle = self.middleware.rejected_host_throttle
        key = throttle.get_rejected_host_key(ip)
        request = RequestFactory().get("/no-such-page/", REMOTE_ADDR="10.0.0.1")
        self.assertIsNone(throttle.throttle_rejected_request(request))
        request = RequestFactory().get("/healthz/", REMOTE_ADDR=ip)
        self.assertIsNone(throttle.throttle_rejected_request(request))
        request = RequestFactory().get("/no-such-page/", REMOTE_ADDR=ip)
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            self.assertIsNone(throttle.throttle_rejected_request(request))
        self.assertIsNone(cache.get(key))
