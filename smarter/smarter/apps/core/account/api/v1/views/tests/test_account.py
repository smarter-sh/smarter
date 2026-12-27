# pylint: disable=wrong-import-position
"""Test the REST API's views of one account and of the list of accounts, AccountView and AccountListView."""

from functools import partial
from http import HTTPStatus
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.api.v1.const import namespace as api_v1_namespace
from smarter.apps.core.account.api.v1.urls import AccountAPINamespaces
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.account.models import Account
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest.error_responses import assert_reports_errors, raising

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)

User = get_user_model()


class TestAccountView(TestAccountMixin):
    """
    Test that a superuser reads, creates and changes accounts through AccountView, and that no one else does.

    A successful POST or PATCH redirects. A body that isn't valid JSON is a 400, and an unknown account id is a 404.
    :meth:`setUp` signs in the test account's admin user as a superuser. Deletion is tested in the classes that follow,
    because it removes the account that the tests of this class share.
    """

    def setUp(self):
        super().setUp()
        self.admin_user.is_superuser = True
        self.admin_user.save()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_view]
        )
        self.url = reverse(self.reverse_name, args=[self.account.id])  # type: ignore

    def test_get_superuser_success(self):
        """Superuser can GET account by id."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_get_non_superuser_success(self):
        """A staff user who isn't a superuser gets a 403."""
        self.admin_user.is_superuser = False
        self.admin_user.save()
        self.client = Client()
        self.client.force_login(self.admin_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)

    def test_get_invalid_id(self):
        """GET with invalid id returns 404."""
        url = reverse(self.reverse_name, args=[999999])
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_post_create_account_success(self):
        """POST creates a new account and user profile."""
        # a name of its own, and a cleanup: every run of this test used to leave an account named
        # test_account_new_name in the database.
        name = f"test_account_views_{self.hash_suffix}"
        self.addCleanup(Account.objects.filter(name=name).delete)
        data = {"name": name}
        response = self.client.post(self.url, data, content_type="application/json")
        self.assertIn(
            response.status_code,
            [HTTPStatus.FOUND, HTTPStatus.SEE_OTHER, HTTPStatus.PERMANENT_REDIRECT, HTTPStatus.TEMPORARY_REDIRECT],
        )
        # Should redirect after creation

    def test_post_invalid_data(self):
        """POST with invalid data returns 400."""
        response = self.client.post(self.url, "notjson", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_patch_superuser_success(self):
        """Superuser can PATCH account by id."""
        patch_data = {"name": "patched_account_name"}
        response = self.client.patch(self.url, patch_data, content_type="application/json")
        self.assertIn(
            response.status_code,
            [HTTPStatus.FOUND, HTTPStatus.SEE_OTHER, HTTPStatus.PERMANENT_REDIRECT, HTTPStatus.TEMPORARY_REDIRECT],
        )
        # Should redirect after patch

    def test_patch_invalid_data(self):
        """PATCH with invalid data returns 400."""
        response = self.client.patch(self.url, "notjson", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_patch_account_not_found(self):
        """PATCH with invalid id returns 404."""
        url = reverse(self.reverse_name, args=[999999])
        patch_data = {"name": "patched_account_name"}
        logger.debug("Testing PATCH with invalid account id. URL: %s, Data: %s", url, patch_data)
        response = self.client.patch(url, patch_data, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)


class TestAccountViewDeleteSuccess(TestAccountMixin):
    """
    Test that a superuser can delete an account.

    The test deletes the class's own account, so it is the only test of its class. The response is a redirect.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_view]
        )
        self.url = reverse(self.reverse_name, args=[self.account.id])  # type: ignore

    def test_delete_superuser_success(self):
        """Superuser can DELETE account by id."""
        self.client = Client()
        self.client.force_login(self.admin_user)
        response = self.client.delete(self.url)
        self.assertIn(
            response.status_code,
            [HTTPStatus.FOUND, HTTPStatus.SEE_OTHER, HTTPStatus.PERMANENT_REDIRECT, HTTPStatus.TEMPORARY_REDIRECT],
        )
        # Should redirect after delete


class TestAccountViewDeleteNotFound(TestAccountMixin):
    """
    Test that deleting an account that doesn't exist is a 404.

    The admin user, a superuser, sends the request with an id that no account has.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_view]
        )
        self.url = reverse(self.reverse_name, args=[self.account.id])  # type: ignore

    def test_delete_account_not_found(self):
        """DELETE with invalid id returns 404."""
        self.client = Client()
        self.client.force_login(self.admin_user)
        url = reverse(self.reverse_name, args=[999999])
        response = self.client.delete(url)
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)


class TestAccountViewDeleteNonSuperuserForbidden(TestAccountMixin):
    """
    Test that a user who isn't a superuser can't delete an account.

    The admin user loses superuser status, and stays a staff user of the account that the request names. The response
    may be a 403 or a 404.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_view]
        )
        self.url = reverse(self.reverse_name, args=[self.account.id])  # type: ignore

    def test_delete_non_superuser_forbidden(self):
        """Non-superuser cannot DELETE account by id."""
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.admin_user.is_superuser = False
        self.admin_user.save()
        self.client.force_login(self.admin_user)
        response = self.client.delete(self.url)
        self.assertIn(response.status_code, [HTTPStatus.NOT_FOUND, HTTPStatus.FORBIDDEN])


class TestAccountListView(TestAccountMixin):
    """
    Test that only a superuser can list the accounts with AccountListView.

    A signed-in user who isn't a superuser gets a 403, and an anonymous request a 401 or a 403. :meth:`setUp` makes the
    admin user a superuser, and creates a client that isn't signed in, so each test signs in the user that it needs.
    """

    def setUp(self):
        self.admin_user.is_superuser = True
        self.admin_user.save()
        super().setUp()
        self.client = Client()
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_list_view]
        )
        self.url = reverse(self.reverse_name)

    def test_get_queryset_superuser(self):
        """A superuser gets the list."""
        self.client = Client()
        self.client.force_login(self.admin_user)
        logger.debug("Testing GET on AccountListView with superuser. URL: %s", self.url)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_get_queryset_non_superuser(self):
        """A staff user who isn't a superuser gets a 403."""
        self.admin_user.is_superuser = False
        self.admin_user.save()
        self.client = Client()
        self.client.force_login(self.admin_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)

    def test_get_queryset_unauthenticated(self):
        """An anonymous request is a 401 or a 403."""
        self.client.logout()
        response = self.client.get(self.url)
        self.assertIn(response.status_code, (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))


class TestAccountViewErrors(TestAccountMixin):
    """
    Test how AccountView reports a client's error and a failure of the server.

    A body that isn't a JSON object, an unknown field, a value that fails validation and a refused delete are each a
    400. Any other failure is a 500 that doesn't include the exception's text. The admin user is signed in as a
    superuser, and ``Account.save()`` and ``Account.get_cached_object()`` are patched to produce the failures.
    """

    def setUp(self):
        super().setUp()
        self.admin_user.is_superuser = True
        self.admin_user.save()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.reverse_name = ":".join(
            [api_namespace, api_v1_namespace, account_namespace, AccountAPINamespaces.account_view]
        )
        self.url = reverse(self.reverse_name, args=[self.account.id])  # type: ignore

    def test_get_without_account_id_returns_own_account(self):
        """GET with account id 0 falls back to the user's own account."""
        response = self.client.get(reverse(self.reverse_name, args=[0]))
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_post_json_list_is_rejected(self):
        """POST with a JSON list instead of a dict returns 400."""
        response = self.client.post(self.url, [1, 2], content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_post_unknown_field_is_rejected(self):
        """POST with a field that Account doesn't have returns 400."""
        response = self.client.post(self.url, {"no_such_field": 1}, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_patch_json_list_is_rejected(self):
        """PATCH with a JSON list instead of a dict returns 400."""
        response = self.client.patch(self.url, [1, 2], content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_patch_uncached_account_returns_404(self):
        """PATCH returns 404 when the account lookup returns nothing."""
        with patch.object(Account, "get_cached_object", return_value=None):
            response = self.client.patch(self.url, {"name": "x"}, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_patch_validation_error_returns_400(self):
        """PATCH returns 400 when saving the account fails validation."""
        with patch.object(Account, "save", side_effect=ValidationError("invalid account")):
            response = self.client.patch(self.url, {"description": "x"}, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_patch_unexpected_error_returns_500(self):
        """PATCH returns 500 when saving the account fails unexpectedly."""
        with patch.object(Account, "save", side_effect=RuntimeError("boom")):
            response = self.client.patch(self.url, {"description": "x"}, content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.INTERNAL_SERVER_ERROR)

    def test_post_reports_errors(self):
        """POST answers a client's error with 400, and any other failure with 500, without its text."""
        send = partial(self.client.post, self.url, {"description": "x"}, content_type="application/json")
        assert_reports_errors(self, send, raising(Account.objects, "create"))

    def test_delete_reports_errors(self):
        """DELETE answers a refused delete with 400, and any other failure with 500; the account is kept."""
        assert_reports_errors(self, partial(self.client.delete, self.url), raising(Account, "delete"))
        self.assertTrue(Account.objects.filter(pk=self.account.pk).exists())
