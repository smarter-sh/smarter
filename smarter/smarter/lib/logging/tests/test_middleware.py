"""Test :class:`smarter.lib.logging.middleware.SmarterRequestLogContextMiddleware`."""

import asyncio
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpResponse
from django.test import RequestFactory

from smarter.lib.logging.middleware import SmarterRequestLogContextMiddleware
from smarter.lib.logging.redis_log_handler import (
    get_user_context,
    request_id_context,
    session_key_context,
    user_id_context,
)
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.narrowing import http_response


class TestSmarterRequestLogContextMiddleware(SmarterTestBase):
    """Test that the logging context is the user's while the view runs, and is reset afterwards."""

    admin_user: User

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # a signed-in user: the middleware reads only its class and username.
        cls.admin_user = User.objects.create_user(username=f"log_context_{cls.hash_suffix}")

    @classmethod
    def tearDownClass(cls):
        cls.admin_user.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        self.seen = []
        patcher = patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get_response(self, request):
        self.seen.append(user_id_context.get())
        return HttpResponse("ok")

    def request(self, path="/dashboard/", user=None, **headers):
        request = self.factory.get(path, headers=headers)
        request.user = user or AnonymousUser()
        return request

    def test_authenticated_user(self):
        middleware = SmarterRequestLogContextMiddleware(self.get_response)
        before = user_id_context.get()
        self.assertEqual(http_response(middleware(self.request(user=self.admin_user))).content, b"ok")
        self.assertEqual(self.seen, [get_user_context(self.admin_user)])
        self.assertEqual(user_id_context.get(), before)

    def test_anonymous_user_gets_a_job_id(self):
        SmarterRequestLogContextMiddleware(self.get_response)(self.request())
        self.assertTrue(self.seen[0])
        self.assertNotEqual(self.seen[0], get_user_context(self.admin_user))

    def test_switch_off_and_amnesty(self):
        middleware = SmarterRequestLogContextMiddleware(self.get_response)
        middleware(self.request("/healthz/", user=self.admin_user))
        with patch("smarter.lib.django.waffle.switch_is_active", return_value=False):
            middleware(self.request(user=self.admin_user))
        self.assertEqual(self.seen, [None, None])

    def test_async(self):
        seen = []

        async def get_response(request):
            seen.append(user_id_context.get())
            return HttpResponse("async ok")

        middleware = SmarterRequestLogContextMiddleware(get_response)
        admin_user = self.admin_user

        async def auser():
            return admin_user

        request = self.request()
        request.auser = auser
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            with_auser = middleware(request)
            assert asyncio.iscoroutine(with_auser)
            self.assertEqual(http_response(asyncio.run(with_auser)).content, b"async ok")
            without_auser = middleware(self.request())  # no auser
            assert asyncio.iscoroutine(without_auser)
            asyncio.run(without_auser)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=False):
            switched_off = middleware(request)
            assert asyncio.iscoroutine(switched_off)
            asyncio.run(switched_off)
        self.assertEqual(seen[0], get_user_context(admin_user))
        self.assertTrue(seen[1])
        self.assertEqual(len(seen), 3)

    def test_async_anonymous_auser(self):
        async def auser():
            return AnonymousUser()

        middleware = SmarterRequestLogContextMiddleware(self.get_response)
        request = self.request()
        request.auser = auser
        context = asyncio.run(middleware.get_async_context(request))
        self.assertNotEqual(context, get_user_context(self.admin_user))

    def test_is_authenticated(self):
        self.assertFalse(SmarterRequestLogContextMiddleware.is_authenticated(None))
        self.assertFalse(SmarterRequestLogContextMiddleware.is_authenticated(AnonymousUser()))
        self.assertTrue(SmarterRequestLogContextMiddleware.is_authenticated(self.admin_user))

    def test_request_id(self):
        """Test that the request's X-Smarter-RequestId tags its logs while the view runs, if it is valid."""
        seen = []

        def get_response(request):
            seen.append(request_id_context.get())
            return HttpResponse("ok")

        middleware = SmarterRequestLogContextMiddleware(get_response)
        middleware(self.request(user=self.admin_user, **{"X-Smarter-RequestId": "0123456789abcdef"}))
        middleware(self.request(user=self.admin_user, **{"X-Smarter-RequestId": "not a request id"}))
        middleware(self.request(user=self.admin_user))
        self.assertEqual(seen, ["0123456789abcdef", None, None])
        self.assertIsNone(request_id_context.get())

    def test_async_request_id(self):
        """Test that an async request's X-Smarter-RequestId tags its logs while the view runs."""
        seen = []

        async def get_response(request):
            seen.append(request_id_context.get())
            return HttpResponse("async ok")

        middleware = SmarterRequestLogContextMiddleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            response = middleware(self.request(**{"X-Smarter-RequestId": "async-request-1"}))
            assert asyncio.iscoroutine(response)
            asyncio.run(response)
        self.assertEqual(seen, ["async-request-1"])
        self.assertIsNone(request_id_context.get())

    def test_get_request_id_without_headers(self):
        self.assertIsNone(SmarterRequestLogContextMiddleware.get_request_id(object()))  # type: ignore[arg-type]

    def test_session_key(self):
        """Test that the request's session_key query parameter tags its logs while the view runs, if it is valid."""
        seen = []

        def get_response(request):
            seen.append(session_key_context.get())
            return HttpResponse("ok")

        session_key = "a" * 64
        middleware = SmarterRequestLogContextMiddleware(get_response)
        middleware(self.request(path=f"/api/v1/llm-clients/1/prompt/?session_key={session_key}", user=self.admin_user))
        middleware(self.request(path="/api/v1/llm-clients/1/prompt/?session_key=not-a-key", user=self.admin_user))
        middleware(self.request(user=self.admin_user))
        self.assertEqual(seen, [session_key, None, None])
        self.assertIsNone(session_key_context.get())

    def test_async_session_key(self):
        """Test that an async request's session_key query parameter tags its logs while the view runs."""
        seen = []

        async def get_response(request):
            seen.append(session_key_context.get())
            return HttpResponse("async ok")

        session_key = "b" * 64
        middleware = SmarterRequestLogContextMiddleware(get_response)
        with patch("smarter.lib.django.waffle.async_switch_is_active", return_value=True):
            response = middleware(self.request(path=f"/?session_key={session_key}"))
            assert asyncio.iscoroutine(response)
            asyncio.run(response)
        self.assertEqual(seen, [session_key])
        self.assertIsNone(session_key_context.get())

    def test_get_session_key_without_a_query(self):
        self.assertIsNone(SmarterRequestLogContextMiddleware.get_session_key(object()))  # type: ignore[arg-type]
