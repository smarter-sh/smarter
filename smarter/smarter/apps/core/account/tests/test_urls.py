# pylint: disable=wrong-import-position
"""Test the account app's urls, and that its retired urls no longer exist."""

from http import HTTPStatus

from django.test import Client
from django.urls import resolve
from django.urls import reverse as django_reverse

from smarter.apps.core.account.urls import AccountReverseNames
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.lib.django.shortcuts import reverse
from smarter.urls.console import ConsoleReverseNames

# our stuff
from .mixins import TestAccountMixin


class TestUrls(TestAccountMixin):
    """
    Test which account urls the web console serves, and that the old pages' urls are a 404.

    The pages of an account belong to the single-page console, so each url must resolve to ConsoleAppView. Older pages
    at these addresses let staff edit another user's roles, so the tests also post to them and check that nothing
    changes.
    """

    def setUp(self):
        """Create a client that isn't signed in."""
        super().setUp()
        self.client = Client()

    def tearDown(self):
        self.client.logout()
        super().tearDown()

    def verify_response(self, reverse_name: str, status_code: int):
        """Assert that a GET of a named url returns ``status_code``."""
        url = reverse(reverse_name)
        response = self.client.get(url)
        self.assertEqual(response.status_code, status_code, url)

    def test_console_pages(self):
        """
        The single-page console serves the sign-in, registration, password reset, account status and dashboard pages.

        See ``smarter.apps.core.platform.console.tests.test_app`` for the pages themselves.
        """
        for name in (
            ConsoleReverseNames.login_view,
            ConsoleReverseNames.register_view,
            "account_password_reset_request",
            f"{AccountReverseNames.namespace}:{AccountReverseNames.ACCOUNT_INACTIVE}",
            f"{AccountReverseNames.namespace}:{AccountReverseNames.ACCOUNT_ALREADY_ASSOCIATED}",
            "dashboard:dashboard",
        ):
            with self.subTest(name=name):
                view = resolve(reverse(name)).func
                self.assertIs(view.view_class, ConsoleAppView)  # type: ignore[attr-defined]
        activate = django_reverse(
            f"{AccountReverseNames.namespace}:{AccountReverseNames.ACCOUNT_ACTIVATE}",
            kwargs={"uidb64": "MQ", "token": "a-token"},
        )
        self.assertEqual(activate, "/account/activate/MQ/a-token/")
        self.assertIs(resolve(activate).func.view_class, ConsoleAppView)  # type: ignore[attr-defined]

    def test_users_page_changes_nobody(self):
        """
        The Users page only serves the console, so a form posted to it changes no user.

        A page at this address once let staff edit any user's ``is_superuser`` flag. The page's API,
        ``/api/web/account/user-editor/``, has its own tests of who may change whom.
        """
        url = reverse(AccountReverseNames.namespace, AccountReverseNames.users)
        self.assertEqual(url, "/account/users/")
        view = resolve(url).func
        self.assertTrue(issubclass(view.view_class, ConsoleAppView))  # type: ignore[attr-defined]

        self.client.force_login(self.admin_user)
        response = self.client.post(
            url,
            data={"user": self.non_admin_user.pk, "is_superuser": "on", "is_staff": "on"},
        )
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        self.non_admin_user.refresh_from_db()
        self.assertFalse(self.non_admin_user.is_superuser)

    def test_retired_urls_are_gone(self):
        """
        The duplicate and unused account urls are a 404, even for a staff user.

        ``/account/user/<id>/`` let staff edit any user's ``is_superuser`` flag.
        """
        self.client.force_login(self.admin_user)
        retired_paths = [
            "/account/login/",
            "/account/logout/",
            "/logout/",
            "/account/activation/",
            "/account/dashboard/profile-image/",
            "/account/dashboard/user-profiles/",
            "/account/register/",
            "/account/api-keys/",
            f"/account/user/{self.non_admin_user.pk}/",
            "/account/deactivate/",
            "/password-confirm/",
            "/dashboard/account/login/",
            "/dashboard/plugins/",
        ]
        for path in retired_paths:
            response = self.client.get(path)
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, path)

        # a POST to the old user page must not change anyone
        response = self.client.post(
            f"/account/user/{self.non_admin_user.pk}/",
            data={"is_superuser": "on", "is_staff": "on"},
        )
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.non_admin_user.refresh_from_db()
        self.assertFalse(self.non_admin_user.is_superuser)
