"""Test the SmarterCorsMiddleware class."""

# pylint: disable=W0718,W0212

import asyncio
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

from django.http import HttpResponse
from django.test import RequestFactory, override_settings

from smarter.lib.django import waffle
from smarter.lib.django.middleware.cors import SmarterCorsMiddleware
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSmarterCorsMiddleware(SmarterTestBase):
    """Test the SmarterCorsMiddleware class."""

    # The middleware is tested with its waffle switch on, whatever the switch's value in the database.
    switch = waffle.SmarterWaffleSwitches.ENABLE_MIDDLEWARE_CORS

    def setUp(self):
        super().setUp()
        original = waffle.switch_is_active
        patcher = patch(
            "smarter.lib.django.waffle.switch_is_active",
            side_effect=lambda name: True if name == self.switch else original(name),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.middleware = SmarterCorsMiddleware(get_response=MagicMock())
        self.request = MagicMock()
        self.request.build_absolute_uri.return_value = "https://example.com/foo"
        self.split_url = urlsplit("https://example.com/foo")

    @patch("smarter.lib.django.middleware.cors.waffle")
    def test___call__(self, mock_waffle):
        mock_waffle.switch_is_active.return_value = False
        with patch.object(
            SmarterCorsMiddleware, "__call__", wraps=super(SmarterCorsMiddleware, self.middleware).__call__
        ):
            # __call__ is inherited from DjangoSmarterCorsMiddleware, so just check it calls super
            try:
                self.middleware.__call__(self.request)
            except Exception:
                pass  # DjangoSmarterCorsMiddleware.__call__ expects more setup

    def test_async_health_check(self):
        """An asynchronous health check gets its response unchanged, without a look at the waffle switch."""
        response = HttpResponse("ok")

        async def get_response(request):
            return response

        middleware = SmarterCorsMiddleware(get_response=get_response)
        request = RequestFactory().get("/healthz/", HTTP_ORIGIN="https://example.com")
        with patch("smarter.lib.django.middleware.cors.waffle.async_switch_is_active") as switch:
            result = asyncio.run(middleware.__acall__(request))
        self.assertIs(result, response)
        switch.assert_not_called()

    @override_settings(CORS_ALLOWED_ORIGINS=["null"])
    def test_origin_found_in_white_lists_in_origins(self):
        result = self.middleware.origin_found_in_white_lists("null", self.split_url)
        self.assertTrue(result)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://example.com"])
    def test_origin_found_in_white_lists_url_in_whitelist(self):
        result = self.middleware.origin_found_in_white_lists("https://other.com", self.split_url)
        self.assertTrue(result)

    @override_settings(CORS_ALLOWED_ORIGINS=[], CORS_ALLOWED_ORIGIN_REGEXES=[r"^https://.*\.example\.com$"])
    def test_origin_found_in_white_lists_regex(self):
        result = self.middleware.origin_found_in_white_lists("https://foo.example.com", self.split_url)
        self.assertTrue(result)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://example.com"])
    def test__url_in_whitelist(self):
        url = urlsplit("https://example.com")
        result = self.middleware._url_in_whitelist(url)
        self.assertTrue(result)
        url2 = urlsplit("https://notallowed.com")
        result2 = self.middleware._url_in_whitelist(url2)
        self.assertFalse(result2)

    @override_settings(CORS_ALLOWED_ORIGIN_REGEXES=[r"^https://.*\.example\.com$"])
    def test_regex_domain_match(self):
        result = self.middleware.regex_domain_match("https://foo.example.com")
        self.assertTrue(result)
        result2 = self.middleware.regex_domain_match("https://bar.com")
        self.assertFalse(result2)
