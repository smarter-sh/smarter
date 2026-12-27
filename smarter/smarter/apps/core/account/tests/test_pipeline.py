"""
Test the pipeline and the middleware of social sign-in, :mod:`smarter.apps.core.account.auth.pipeline`.

No profile image is fetched, because ``requests.head`` is patched.
"""

import asyncio
from http import HTTPStatus
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth.models import User
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory
from social_core.exceptions import AuthAlreadyAssociated

from smarter.apps.core.account.auth import pipeline
from smarter.apps.core.account.caching import get_cached_avatar_url
from smarter.apps.core.account.models import UserProfile
from smarter.lib.unittest.narrowing import http_response

from .factories import admin_user_factory
from .mixins import TestAccountMixin

MODULE = "smarter.apps.core.account.auth.pipeline"
IMAGE = "https://example.com/picture.png"
SECOND_IMAGE = "https://example.com/second-picture.png"


class TestPipeline(TestAccountMixin):
    """
    Test the pipeline's steps: create_user(), user_details() and redirect_inactive_account().

    A new user is created inactive, with a profile in the Smarter account and the language of the request. A provider
    may leave out the names or the image, and an image that can't be fetched changes nothing. An inactive user is
    redirected. The tests call the steps directly, as python-social-auth does.
    """

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()

    def test_create_user_existing(self):
        self.assertEqual(
            pipeline.create_user(None, {}, None, user=self.admin_user), {"is_new": False, "user": self.admin_user}
        )

    def test_create_user_new(self):
        """Test that a new user is inactive, with a profile in the Smarter account."""
        username = "test_pipeline_new_user"
        self.addCleanup(User.objects.filter(username=username).delete)
        strategy = MagicMock()
        strategy.create_user.side_effect = lambda **fields: User.objects.create(**fields)
        details = {"username": username, "email": "new@example.com", "first_name": "New", "last_name": "User"}
        result = pipeline.create_user(strategy, details, None)
        self.assertTrue(result["is_new"])
        self.assertFalse(result["user"].is_active)
        self.assertTrue(UserProfile.objects.filter(user=result["user"]).exists())

    def test_create_user_stores_the_request_language(self):
        """Test that a new user's preferred language is the one that the request activated."""
        # pylint: disable=import-outside-toplevel
        from django.utils import translation

        username = "test_pipeline_language_user"
        self.addCleanup(User.objects.filter(username=username).delete)
        strategy = MagicMock()
        strategy.create_user.side_effect = lambda **fields: User.objects.create(**fields)
        details = {"username": username, "email": "language@example.com", "first_name": "New", "last_name": "User"}
        with translation.override("pt-br"):
            result = pipeline.create_user(strategy, details, None)
        self.assertEqual(UserProfile.objects.get(user=result["user"]).language, "pt-br")

    def test_create_user_without_names(self):
        """A user is created if the provider sends no names, as GitHub often doesn't."""
        username = "test_pipeline_unnamed_user"
        self.addCleanup(User.objects.filter(username=username).delete)
        strategy = MagicMock()
        strategy.create_user.side_effect = lambda **fields: User.objects.create(**fields)
        result = pipeline.create_user(strategy, {"username": username, "email": "unnamed@example.com"}, None)
        self.assertTrue(result["is_new"])
        self.assertEqual(result["user"].first_name, "")

    def test_create_user_without_username(self):
        self.assertEqual(
            pipeline.create_user(MagicMock(), {"email": "x@example.com"}, None), {"is_new": False, "user": None}
        )

    def test_user_details(self):
        """Test that the user's names and email are updated, and the profile image is stored."""
        self.addCleanup(
            User.objects.filter(pk=self.non_admin_user.pk).update,
            first_name=self.non_admin_user.first_name,
            last_name=self.non_admin_user.last_name,
            email=self.non_admin_user.email,
        )
        self.assertIsNone(pipeline.user_details(None, {}, None))
        details = {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com"}
        with patch(f"{MODULE}.requests.head", return_value=MagicMock(status_code=HTTPStatus.OK)) as head:
            pipeline.user_details(None, details, None, user=self.non_admin_user, response={"picture": IMAGE})
        head.assert_called_once_with(IMAGE, timeout=1)
        user = User.objects.get(pk=self.non_admin_user.pk)
        self.assertEqual((user.first_name, user.last_name, user.email), ("Ada", "Lovelace", "ada@example.com"))
        self.assertEqual(UserProfile.objects.get(pk=self.non_admin_user_profile.pk).profile_image_url, IMAGE)

    def test_user_details_github_avatar(self):
        """GitHub's ``avatar_url`` is stored like the ``picture`` of Google and LinkedIn, and the console shows it."""
        user = self.non_admin_user
        UserProfile.objects.filter(pk=self.non_admin_user_profile.pk).update(profile_image_url=None)
        self.addCleanup(get_cached_avatar_url, user_id=user.id, invalidate=True)
        self.addCleanup(UserProfile.objects.filter(pk=self.non_admin_user_profile.pk).update, profile_image_url=None)
        details = {"first_name": user.first_name, "last_name": user.last_name, "email": user.email}
        self.assertNotEqual(get_cached_avatar_url(user_id=user.id, invalidate=True), IMAGE)
        with patch(f"{MODULE}.requests.head", return_value=MagicMock(status_code=HTTPStatus.OK)):
            pipeline.user_details(None, details, None, user=user, response={"avatar_url": IMAGE})
        self.assertEqual(UserProfile.objects.get(pk=self.non_admin_user_profile.pk).profile_image_url, IMAGE)
        self.assertEqual(get_cached_avatar_url(user_id=user.id), IMAGE)

    def test_user_details_with_several_accounts(self):
        """The image is stored in the user's profile of every account that they belong to."""
        user = self.non_admin_user
        other_user, other_account, other_profile = admin_user_factory()
        self.addCleanup(other_account.delete)
        self.addCleanup(other_user.delete)
        self.addCleanup(other_profile.delete)
        second_profile = UserProfile.objects.create(user=user, account=other_account, is_test=True)
        self.addCleanup(UserProfile.objects.filter(pk=self.non_admin_user_profile.pk).update, profile_image_url=None)
        self.addCleanup(second_profile.delete)
        details = {"first_name": user.first_name, "last_name": user.last_name, "email": user.email}
        with patch(f"{MODULE}.requests.head", return_value=MagicMock(status_code=HTTPStatus.OK)):
            pipeline.user_details(None, details, None, user=user, response={"picture": SECOND_IMAGE})
        for profile in (self.non_admin_user_profile, second_profile):
            with self.subTest(profile=profile.pk):
                saved_profile = UserProfile.objects.get(pk=profile.pk)
                self.assertEqual(saved_profile.profile_image_url, SECOND_IMAGE)

    def test_user_details_without_image(self):
        """Test that an unchanged user, a missing image and an image that can't be fetched change nothing."""
        user = self.non_admin_user
        details = {"first_name": user.first_name, "last_name": user.last_name, "email": user.email}
        self.assertIsNone(pipeline.user_details(None, details, None, user=user))
        with patch(f"{MODULE}.requests.head", return_value=MagicMock(status_code=HTTPStatus.NOT_FOUND)):
            self.assertIsNone(pipeline.user_details(None, details, None, user=user, response={"picture": IMAGE}))
        with patch(f"{MODULE}.requests.head", side_effect=requests.RequestException("down")):
            self.assertIsNone(pipeline.user_details(None, details, None, user=user, response={"picture": IMAGE}))

    def test_redirect_inactive_account(self):
        request = self.factory.get("/")
        SessionMiddleware(lambda r: None).process_request(request)  # type: ignore[arg-type]
        strategy = MagicMock(request=request)
        self.assertIsNone(pipeline.redirect_inactive_account(strategy, {}, user=self.admin_user))
        inactive = MagicMock(is_active=False)
        self.assertEqual(pipeline.redirect_inactive_account(strategy, {}, user=inactive).status_code, HTTPStatus.FOUND)


class TestSmarterSocialAuthExceptionMiddleware(TestAccountMixin):
    """
    Test that a social account that already belongs to another user is redirected to a page that explains it.

    Every other request passes through the middleware, synchronous or asynchronous. The parent class's
    ``process_exception()`` is patched.
    """

    def test_call(self):
        middleware = pipeline.SmarterSocialAuthExceptionMiddleware(lambda request: HttpResponse("ok"))
        self.assertEqual(http_response(middleware(RequestFactory().get("/"))).content, b"ok")

    def test_async_call(self):
        async def get_response(request):
            return HttpResponse("async ok")

        middleware = pipeline.SmarterSocialAuthExceptionMiddleware(get_response)
        pending = middleware(RequestFactory().get("/"))
        assert asyncio.iscoroutine(pending)
        self.assertEqual(http_response(asyncio.run(pending)).content, b"async ok")

    def test_process_exception(self):
        middleware = pipeline.SmarterSocialAuthExceptionMiddleware(lambda request: HttpResponse("ok"))
        request = RequestFactory().get("/")
        response = middleware.process_exception(request, AuthAlreadyAssociated(MagicMock()))
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        with patch(
            "social_django.middleware.SocialAuthExceptionMiddleware.process_exception", return_value=None
        ) as parent:
            self.assertIsNone(middleware.process_exception(request, ValueError("other")))
        parent.assert_called_once()
