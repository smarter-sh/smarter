"""Test :class:`smarter.apps.llmclient.middleware.security.SmarterSecurityMiddleware` on a deployed LLMClient's host."""

from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, override_settings

from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.llmclient.middleware.security import SmarterSecurityMiddleware
from smarter.apps.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings

MODULE = "smarter.apps.llmclient.middleware.security"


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
            probe_throttle.get_strikes_key(ip),
            probe_throttle.get_hold_key(ip),
        ]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)
        return ip

    def test_the_deployed_hosts_paths_pass(self):
        """
        The endpoints page and its message catalog pass (issue #962).

        The page at ``/`` requests ``/jsi18n/`` from the same host, which used to receive 400.
        """
        for path in ("/", "/config/", "/prompt/", "/jsi18n/"):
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

    def test_other_rejected_paths_are_not_counted(self):
        """A rejected path that isn't sensitive, e.g. a mistyped one, counts toward no throttle."""
        ip = self.public_ip(11)
        limit = self.middleware.probe_throttle.THROTTLE_LIMIT
        for _ in range(limit + 1):
            with self.assertLogs(MODULE, level="WARNING"):
                response = self.rejected("/jsi18n/extra/", ip=ip)
            self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
