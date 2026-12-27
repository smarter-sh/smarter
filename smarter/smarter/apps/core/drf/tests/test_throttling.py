"""Test the limits on the rate of requests, :mod:`smarter.lib.django.throttling`."""

from unittest.mock import Mock, patch

from cache_results import lazy_cache
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from rest_framework.response import Response
from rest_framework.views import APIView

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib.django.throttling import (
    CREDENTIALS_THROTTLE_RATE,
    SMARTER_THROTTLE_CLASSES,
    SmarterAnonRateThrottle,
    SmarterCacheFailOpenThrottleMixin,
    SmarterCredentialsRateThrottle,
    SmarterUserRateThrottle,
    credentials_throttle_wait,
    throttle_wait,
)
from smarter.lib.unittest.cache_outage import unreachable_cache

MODULE = "smarter.lib.django.throttling"

#: A documentation address, reserved by RFC 5737, so that no other test shares its counter.
CLIENT_IP = "192.0.2.17"


def rates(anon="2/minute", user="3/minute") -> Mock:
    """
    Return a stand-in for ``smarter_settings`` with these throttle rates.

    :param anon: The rate of anonymous requests, or None for no limit.
    :param user: The rate of an authenticated user's requests, or None for no limit.
    :returns: The settings.
    """
    return Mock(app_api_throttle_rate_anon=anon, app_api_throttle_rate_user=user)


class TestThrottling(TestAccountMixin):
    """
    Test how many requests an anonymous client and an authenticated user may make, and how long they then wait.

    The limits protect the platform from a client that sends too many requests. An anonymous client is counted by its
    address and an authenticated user by their id, so users who share an address don't use up each other's requests. The
    rates come from ``smarter_settings``. ``throttle_wait()`` applies them to plain Django views, and returns the
    seconds to wait, or None.

    The tests patch the settings with :func:`rates`, so that a few requests reach a limit. :meth:`tearDown` deletes the
    counters from the cache.
    """

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        self.view = Mock()

    def tearDown(self):
        lazy_cache.delete_many(
            [
                f"throttle_anon_{CLIENT_IP}",
                f"throttle_user_{CLIENT_IP}",
                f"throttle_user_{self.non_admin_user.pk}",
            ]
        )
        super().tearDown()

    def request(self, user=None):
        request = self.factory.post("/api/v1/prompt/", REMOTE_ADDR=CLIENT_IP)
        request.user = user or AnonymousUser()
        return request

    def test_default_throttle_classes(self):
        """Test that Django REST Framework's views use the Smarter throttles by default."""
        self.assertEqual(
            settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"],
            [f"{cls.__module__}.{cls.__name__}" for cls in SMARTER_THROTTLE_CLASSES],
        )

    def test_rates_come_from_smarter_settings(self):
        with patch(f"{MODULE}.smarter_settings", rates()):
            self.assertEqual(SmarterAnonRateThrottle().get_rate(), "2/minute")
            self.assertEqual(SmarterUserRateThrottle().get_rate(), "3/minute")

    def test_anonymous_client_is_throttled_by_ip(self):
        """Test that an anonymous client that exceeds its rate waits between a second and a minute."""
        with patch(f"{MODULE}.smarter_settings", rates()):
            self.assertIsNone(throttle_wait(self.request(), self.view))
            self.assertIsNone(throttle_wait(self.request(), self.view))
            wait = throttle_wait(self.request(), self.view)
        self.assertIsInstance(wait, int)
        assert wait is not None
        self.assertGreaterEqual(wait, 1)
        self.assertLessEqual(wait, 60)

    def test_authenticated_user_is_throttled_by_user(self):
        """Test that a user is limited by the user rate, and doesn't use up the anonymous rate of their address."""
        with patch(f"{MODULE}.smarter_settings", rates()):
            for _ in range(3):
                self.assertIsNone(throttle_wait(self.request(user=self.non_admin_user), self.view))
            self.assertIsNotNone(throttle_wait(self.request(user=self.non_admin_user), self.view))
            # the user's requests didn't count against the anonymous client at the same address
            self.assertIsNone(throttle_wait(self.request(), self.view))

    def test_disabled_throttles(self):
        """Test that a rate of None sets no limit."""
        with patch(f"{MODULE}.smarter_settings", rates(anon=None, user=None)):
            for _ in range(5):
                self.assertIsNone(throttle_wait(self.request(), self.view))
                self.assertIsNone(throttle_wait(self.request(user=self.non_admin_user), self.view))


#: Another documentation address, so that the credentials counter is this test's own.
CREDENTIALS_CLIENT_IP = "192.0.2.18"


class TestCredentialsThrottle(TestAccountMixin):
    """
    Test the limit on sign-ins, sign-ups and password reset requests from one address.

    The limit slows an attacker who guesses passwords, so it is a fixed, low rate and doesn't come from the settings.
    Signing in doesn't reset it, or an attacker with an account of their own could continue without a limit. One test
    checks the real rate, and the other patches it to two attempts per minute.
    """

    def tearDown(self):
        lazy_cache.delete(f"throttle_credentials_{CREDENTIALS_CLIENT_IP}")
        super().tearDown()

    def test_rate_is_strict(self):
        """The limit is ten attempts per minute."""
        self.assertEqual(CREDENTIALS_THROTTLE_RATE, "10/minute")

    def test_throttles_an_address_after_its_limit(self):
        """An address that has used its attempts must wait, even for a request with a signed-in user."""
        request = RequestFactory().post("/api/web/account/login/", REMOTE_ADDR=CREDENTIALS_CLIENT_IP)
        request.user = self.non_admin_user
        with patch(f"{MODULE}.CREDENTIALS_THROTTLE_RATE", "2/minute"):
            self.assertIsNone(credentials_throttle_wait(request, Mock()))
            self.assertIsNone(credentials_throttle_wait(request, Mock()))
            wait = credentials_throttle_wait(request, Mock())
        self.assertIsNotNone(wait)
        self.assertGreaterEqual(wait, 1)  # type: ignore[arg-type]


class TestThrottlesWhileTheCacheIsDown(TestAccountMixin):
    """
    Test that every throttle allows requests during a Redis outage, rather than raise an error (#1091).

    The throttles count requests in the cache. If it is unavailable, the platform serves requests without a limit
    instead of refusing them, sign-ins included. Each such request is logged as a warning, without the client's address.

    The tests replace each throttle's cache with one that fails, and most set limits that the second request would
    exceed.
    """

    def request(self, user=None):
        request = RequestFactory().post("/api/v1/prompt/", REMOTE_ADDR=CLIENT_IP)
        request.user = user or AnonymousUser()
        return request

    def test_every_throttle_is_a_fail_open_throttle(self):
        throttle_classes = [*SMARTER_THROTTLE_CLASSES, SmarterCredentialsRateThrottle]
        for throttle_class in throttle_classes:
            with self.subTest(throttle=throttle_class.__name__):
                self.assertTrue(issubclass(throttle_class, SmarterCacheFailOpenThrottleMixin))
                # the mixin's allow_request() comes before Django REST Framework's.
                self.assertIs(throttle_class.allow_request, SmarterCacheFailOpenThrottleMixin.allow_request)

    def test_throttle_wait_lets_requests_through(self):
        """Requests are allowed beyond the rate, with a warning that has no traceback and no address."""
        with (
            patch(f"{MODULE}.smarter_settings", rates(anon="1/minute", user="1/minute")),
            patch.object(SmarterAnonRateThrottle, "cache", unreachable_cache()),
            patch.object(SmarterUserRateThrottle, "cache", unreachable_cache()),
            self.assertLogs(MODULE, level="WARNING") as logs,
        ):
            for _ in range(3):
                self.assertIsNone(throttle_wait(self.request(), Mock()))
                self.assertIsNone(throttle_wait(self.request(user=self.non_admin_user), Mock()))
        output = "\n".join(logs.output)
        self.assertIn("SmarterAnonRateThrottle unthrottled", output)
        self.assertIn("SmarterUserRateThrottle unthrottled", output)
        self.assertNotIn("Traceback", output)
        self.assertNotIn(CLIENT_IP, output)

    def test_credentials_throttle_lets_requests_through(self):
        """Sign-ins are allowed beyond the rate, each with a warning.

        This is a deliberate choice.
        """
        request = RequestFactory().post("/api/web/account/login/", REMOTE_ADDR=CREDENTIALS_CLIENT_IP)
        request.user = AnonymousUser()
        with (
            patch(f"{MODULE}.CREDENTIALS_THROTTLE_RATE", "1/minute"),
            patch.object(SmarterCredentialsRateThrottle, "cache", unreachable_cache()),
            self.assertLogs(MODULE, level="WARNING") as logs,
        ):
            for _ in range(3):
                self.assertIsNone(credentials_throttle_wait(request, Mock()))
        self.assertEqual(len(logs.output), 3)
        self.assertIn("/api/web/account/login/", logs.output[0])

    def test_a_drf_view_answers_while_the_cache_is_down(self):
        """A Django REST Framework view with the default throttles still answers."""

        class PingView(APIView):
            """
            A view with the default throttles that returns ``ok``.

            It has no authentication or permission classes, so the test needs no user, and only a throttle could refuse
            the request.
            """

            authentication_classes: list = []
            permission_classes: list = []

            def get(self, request):
                return Response({"ok": True})

        request = RequestFactory().get("/ping/", REMOTE_ADDR=CLIENT_IP)
        with (
            patch(f"{MODULE}.smarter_settings", rates()),
            patch.object(SmarterAnonRateThrottle, "cache", unreachable_cache()),
            patch.object(SmarterUserRateThrottle, "cache", unreachable_cache()),
            self.assertLogs(MODULE, level="WARNING"),
        ):
            response = PingView.as_view()(request)
        self.assertEqual(response.status_code, 200)
