# pylint: disable=wrong-import-position
"""Test the REST API's view of a user profile, UserProfileView."""

from functools import partial
from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.api.v1.const import namespace as api_v1_namespace
from smarter.apps.core.account.api.v1.urls import AccountAPINamespaces
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest.error_responses import assert_reports_errors, raising

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


class TestUserProfileView(TestAccountMixin):
    """
    Test reading a user profile through UserProfileView, and that the view refuses POST and PATCH.

    A user who isn't a superuser is refused, and an unknown id is a 404. :meth:`setUp` signs in the admin user, and
    :attr:`url` is their own profile's. Deletion is tested in the classes that follow, because it removes the profile
    that the tests of this class share.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(self.reverse_name, args=[self.user_profile.id])  # type: ignore

    def test_get_superuser_success(self):
        """A superuser's request finds the profile, whatever else the response is."""
        response = self.client.get(self.url)
        self.assertNotEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_get_non_superuser_forbidden(self):
        """Non-superuser cannot GET user profile by id."""
        self.admin_user.is_superuser = False
        self.admin_user.save()
        response = self.client.get(self.url)
        self.assertIn(response.status_code, [HTTPStatus.NOT_FOUND, HTTPStatus.FORBIDDEN])

    def test_get_invalid_id(self):
        """GET with invalid id returns 404."""
        url = reverse(self.reverse_name, args=[999999])
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_post_not_allowed(self):
        """POST is not allowed."""
        response = self.client.post(self.url, data={})
        self.assertIn(response.status_code, [HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND, HTTPStatus.FORBIDDEN])

    def test_patch_not_allowed(self):
        """PATCH is not allowed."""
        response = self.client.patch(self.url, data={})
        self.assertIn(response.status_code, [HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND, HTTPStatus.FORBIDDEN])


class TestUserProfileViewDeleteNonSuperuser(TestAccountMixin):
    """
    Test that a user who isn't a superuser can't delete a user profile.

    :meth:`setUp` removes the admin user's superuser status before signing them in. The request, for their own profile,
    is a 403.
    """

    def setUp(self):
        super().setUp()
        self.admin_user.is_superuser = False
        self.admin_user.save()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(self.reverse_name, args=[self.user_profile.id])  # type: ignore

    def test_delete_non_superuser_forbidden(self):
        """Non-superuser cannot DELETE user profile by id."""
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)


class TestUserProfileViewDeleteInvalidID(TestAccountMixin):
    """
    Test that deleting a user profile that doesn't exist is refused.

    The admin user, a superuser, sends the request with an id that no profile has. The response may be a 403 or a 404.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(self.reverse_name, args=[self.user_profile.id])  # type: ignore

    def test_delete_invalid_id(self):
        """DELETE with invalid id returns 403 or 404."""
        url = reverse(self.reverse_name, args=[999999])
        response = self.client.delete(url)
        # Depending on logic, could be 403 or 404
        self.assertIn(response.status_code, [HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND])


class TestUserProfileViewDeleteInternalError(TestAccountMixin):
    """
    Test that deleting a user profile that was already deleted is a 404.

    The test deletes the non-admin user's profile from the database, then requests its deletion as a superuser.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(self.reverse_name, args=[self.non_admin_user_profile.id])  # type: ignore

    def test_delete_internal_error(self):
        """Deleting a profile that is already gone is a 404."""
        # Simulate error by deleting user_profile before delete
        self.non_admin_user_profile.delete()
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)


class TestUserProfileViewDeleteErrors(TestAccountMixin):
    """
    Test how UserProfileView reports a delete that is refused and one that fails.

    A refusal is a 400 and any other failure a 500, and the profile remains. ``UserProfile.delete()`` is patched to
    raise each error, and the request is a superuser's, for the non-admin user's profile.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.addCleanup(self.client.logout)
        reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(reverse_name, args=[self.non_admin_user_profile.id])  # type: ignore

    def test_delete_reports_errors(self):
        """A refused delete is a bad request, and any other failure an internal error; the profile is kept."""
        assert_reports_errors(self, partial(self.client.delete, self.url), raising(UserProfile, "delete"))
        self.assertTrue(UserProfile.objects.filter(pk=self.non_admin_user_profile.pk).exists())


class TestUserProfileViewDeleteSuperuserSuccess(TestAccountMixin):
    """
    Test that a superuser can delete a user profile.

    The test deletes the admin user's own profile, so it is the only test of its class. The response is a redirect.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.user_profile_view]
        )
        self.url = reverse(self.reverse_name, args=[self.user_profile.id])  # type: ignore

    def test_delete_superuser_success(self):
        """Superuser can DELETE user profile by id."""
        response = self.client.delete(self.url)
        self.assertIn(response.status_code, [HTTPStatus.FOUND, HTTPStatus.SEE_OTHER])
        # Should redirect after delete
