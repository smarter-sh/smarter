"""Test :mod:`smarter.apps.core.journal.middleware`, which notes when each request started."""

import time

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory
from rest_framework.request import Request

from smarter.apps.core.journal.middleware import (
    SmarterRequestTimerMiddleware,
    request_started,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


def ok(request: HttpRequest) -> HttpResponse:
    """The next middleware's response, which these tests don't look at."""
    return HttpResponse()


class TestSmarterRequestTimerMiddleware(SmarterTestBase):
    """The middleware notes when a request started, before any other does its work."""

    def test_the_start(self):
        request = RequestFactory().get("/")
        self.assertIsNone(request_started(request))
        before = time.monotonic()
        SmarterRequestTimerMiddleware(ok)(request)
        started = request_started(request)
        assert started is not None
        self.assertGreaterEqual(started, before)
        self.assertLessEqual(started, time.monotonic())

    def test_a_rest_framework_request(self):
        """A DRF request has its Django request's start."""
        request = RequestFactory().get("/")
        SmarterRequestTimerMiddleware(ok)(request)
        self.assertEqual(request_started(Request(request)), request_started(request))

    def test_it_is_the_first_middleware(self):
        self.assertEqual(settings.MIDDLEWARE[0], "smarter.apps.core.journal.middleware.SmarterRequestTimerMiddleware")
