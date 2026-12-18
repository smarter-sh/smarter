"""Test :class:`smarter.lib.django.middleware.excessive_404.SmarterBlockExcessive404Middleware`."""

import asyncio
from http import HTTPStatus
from unittest.mock import patch

from cache_results import lazy_cache as cache
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse, HttpResponseNotFound
from django.test import RequestFactory

from smarter.lib.django.middleware.excessive_404 import (
    SmarterBlockExcessive404Middleware,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.cache_outage import unreachable_cache
from smarter.lib.unittest.narrowing import http_response

MODULE = "smarter.lib.django.middleware.excessive_404"


class TestSmarterBlockExcessive404Middleware(SmarterTestBase):
    """Test that 404s are counted for each anonymous client ip."""

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        patcher = patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ip = "8.8.7.7"
        self.key = SmarterBlockExcessive404Middleware.get_throttle_key(self.ip)
        cache.delete(self.key)
        self.addCleanup(cache.delete, self.key)

    def request(self, path="/not-found/", ip=None):
        request = self.factory.get(path, REMOTE_ADDR=ip or self.ip)
        request.user = AnonymousUser()
        return request

    def test_404_is_counted(self):
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        for count in range(1, 4):
            self.assertEqual(http_response(middleware(self.request())).status_code, HTTPStatus.NOT_FOUND)
            self.assertEqual(cache.get(self.key), count)

    def test_not_counted(self):
        """Test that a 200, an amnesty path, a private ip, an authenticated user and the switch off aren't counted."""
        ok = SmarterBlockExcessive404Middleware(lambda request: HttpResponse("ok"))
        not_found = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        ok(self.request())
        not_found(self.request("/healthz/"))
        not_found(self.request(ip="10.0.0.1"))
        with patch(f"{MODULE}.is_authenticated_request", return_value=True):
            not_found(self.request())
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            not_found(self.request())
        self.assertIsNone(cache.get(self.key))

    def test_schema_paths_ignored(self):
        """Test that schema lookups are neither counted nor blocked, sync and async."""
        paths = ["/api/v1/cli/schema/Chatbot", "/api/v1/cli/json-schema/Chatbot/"]
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        for path in paths:
            middleware(self.request(path))
        self.assertIsNone(cache.get(self.key))

        cache.set(self.key, SmarterBlockExcessive404Middleware.THROTTLE_LIMIT, timeout=60)
        for path in paths:
            self.assertEqual(http_response(middleware(self.request(path))).status_code, HTTPStatus.NOT_FOUND)

        async def get_response(request):
            return HttpResponseNotFound()

        middleware = SmarterBlockExcessive404Middleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            for path in paths:
                response = middleware(self.request(path))
                assert asyncio.iscoroutine(response)
                self.assertEqual(http_response(asyncio.run(response)).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(cache.get(self.key), SmarterBlockExcessive404Middleware.THROTTLE_LIMIT)

    def test_throttled_client_gets_403(self):
        """Test that _process_response() refuses a client that has exceeded the limit."""
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        cache.set(self.key, SmarterBlockExcessive404Middleware.THROTTLE_LIMIT, timeout=60)
        response = middleware._process_response(
            self.request(), HttpResponseNotFound()
        )  # pylint: disable=protected-access
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)

    def test_throttled_client_is_blocked(self):
        """Test that the middleware blocks a client that has exceeded the limit, sync and async."""
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        cache.set(self.key, SmarterBlockExcessive404Middleware.THROTTLE_LIMIT, timeout=60)
        self.assertEqual(http_response(middleware(self.request())).status_code, HTTPStatus.FORBIDDEN)

        async def get_response(request):
            return HttpResponseNotFound()

        middleware = SmarterBlockExcessive404Middleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            blocked = middleware(self.request())
            assert asyncio.iscoroutine(blocked)
            self.assertEqual(http_response(asyncio.run(blocked)).status_code, HTTPStatus.FORBIDDEN)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=False):
            unblocked = middleware(self.request())
            assert asyncio.iscoroutine(unblocked)
            self.assertEqual(http_response(asyncio.run(unblocked)).status_code, HTTPStatus.NOT_FOUND)

    def test_log_sampling(self):
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        with patch(f"{MODULE}.logger") as logger:
            middleware.log_404_event(self.request(), blocked_count=1)
            logger.debug.assert_not_called()
            middleware.log_404_event(self.request(), blocked_count=middleware.LOG_SAMPLE_RATE)
            logger.debug.assert_called_once()

    def test_log_names_the_path_not_the_client_ip(self):
        """Neither the 403's warning nor the sampled 404 names the client's ip, which is personal data (issue #1309)."""
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        with patch(f"{MODULE}.logger") as logger:
            middleware(self.request("/first-probe/"))
            cache.set(self.key, SmarterBlockExcessive404Middleware.THROTTLE_LIMIT, timeout=60)
            blocked = http_response(middleware(self.request("/one-probe-too-many/")))
        self.assertEqual(blocked.status_code, HTTPStatus.FORBIDDEN)
        logger.debug.assert_called_once()
        logger.warning.assert_called_once()
        self.assertIn("/first-probe/", logger.debug.call_args.args)
        self.assertIn("/one-probe-too-many/", logger.warning.call_args.args)
        self.assertNotIn(self.ip, str(logger.mock_calls))

    def test_async(self):
        async def get_response(request):
            return HttpResponseNotFound()

        middleware = SmarterBlockExcessive404Middleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            response = middleware(self.request())
            assert asyncio.iscoroutine(response)
            self.assertEqual(http_response(asyncio.run(response)).status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(cache.get(self.key), 1)

    def test_404s_pass_while_the_cache_is_down(self):
        """During a Redis outage a 404 is answered, not a 500, and nothing is counted (issue #1091)."""
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        with patch(f"{MODULE}.cache", unreachable_cache()), self.assertLogs(MODULE, level="WARNING") as logs:
            for _ in range(SmarterBlockExcessive404Middleware.THROTTLE_LIMIT + 1):
                self.assertEqual(http_response(middleware(self.request())).status_code, HTTPStatus.NOT_FOUND)
        self.assertIn("not counting the 404 of /not-found/", logs.output[0])
        self.assertNotIn(self.ip, "\n".join(logs.output))
        self.assertNotIn("Traceback", "\n".join(logs.output))

    def test_a_count_that_cannot_be_written_is_skipped(self):
        middleware = SmarterBlockExcessive404Middleware(lambda request: HttpResponseNotFound())
        with patch(f"{MODULE}.cache", unreachable_cache()), self.assertLogs(MODULE, level="WARNING") as logs:
            middleware.increment_throttle(self.key)
        self.assertEqual(len(logs.output), 1)
        self.assertIsNone(cache.get(self.key))
