# pylint: disable=wrong-import-position
"""Test the REST API's routes of an account's contacts and users."""

from functools import partial
from http import HTTPStatus

from django.test import Client

from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.api.v1.const import namespace as v1_namespace
from smarter.apps.core.account.api.v1.urls import AccountAPINamespaces
from smarter.apps.core.account.const import namespace as account_namespace
from smarter.apps.core.account.models import AccountContact
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest.error_responses import assert_reports_errors, raising

# our stuff
from .factories import factory_account_teardown, mortal_user_factory
from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


class TestUrls(TestAccountMixin):
    """
    Test reading and deleting account contacts, and listing users, with the REST API.

    Only a superuser may read or delete a contact. Deleting one also deletes the signed-in user's own contact in the
    account; if they have none, nothing is deleted. A refused delete is a 400 and any other failure a 500. :meth:`setUp`
    signs in the admin user as a superuser.
    """

    namespace = ":".join([api_namespace, v1_namespace, account_namespace])

    def setUp(self):
        """Sign in the admin user as a superuser."""
        super().setUp()
        self.client = Client()
        self.admin_user.is_superuser = True
        self.admin_user.save()
        self.client.force_login(self.admin_user)

    def tearDown(self):

        if self.client:
            self.client.logout()

        self.client = None  # type: ignore[assignment]  # drops the test client; TestCase types it as a Client

        super().tearDown()

    def test_account_list_view(self):
        """A superuser gets the list of account contacts."""
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_list_view])
        response = self.client.get(reverse(reverse_name))  # type: ignore
        self.assertEqual(response.status_code, HTTPStatus.OK)

        json_data = response.json()
        self.assertIsNotNone(json_data)

    def test_account_contact_view(self):
        """A superuser gets one account contact."""

        some_contact = AccountContact.objects.first()
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_view])
        response = self.client.get(reverse(reverse_name, args=[str(some_contact.id)]))  # type: ignore

        self.assertEqual(response.status_code, HTTPStatus.OK)

        json_data = response.json()
        self.assertIsNotNone(json_data)

    def test_account_contact_delete(self):
        """Test that deleting a contact also deletes the request user's contact, found by email."""
        contact = AccountContact.objects.create(
            account=self.account,
            email=f"delete-me-{self.hash_suffix}@example.com",
            first_name="Delete",
            last_name="Me",
            welcomed=True,
        )
        user_contact, _ = AccountContact.objects.get_or_create(
            account=self.account, email=self.admin_user.email, defaults={"welcomed": True}
        )
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_view])
        try:
            response = self.client.delete(reverse(reverse_name, args=[str(contact.id)]))  # type: ignore

            self.assertEqual(response.status_code, HTTPStatus.FOUND)
            self.assertFalse(AccountContact.objects.filter(pk=contact.pk).exists())
            self.assertFalse(AccountContact.objects.filter(pk=user_contact.pk).exists())
        finally:
            AccountContact.objects.filter(pk__in=[contact.pk, user_contact.pk]).delete()

    def test_account_contact_delete_without_user_contact(self):
        """Test that nothing is deleted when the request user has no contact in the account."""
        contact = AccountContact.objects.create(
            account=self.account,
            email=f"keep-me-{self.hash_suffix}@example.com",
            first_name="Keep",
            last_name="Me",
            welcomed=True,
        )
        AccountContact.objects.filter(account=self.account, email=self.admin_user.email).delete()
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_view])
        try:
            response = self.client.delete(reverse(reverse_name, args=[str(contact.id)]))  # type: ignore

            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
            self.assertTrue(AccountContact.objects.filter(pk=contact.pk).exists())
        finally:
            contact.delete()

    def test_account_contact_delete_reports_errors(self):
        """A refused delete is a 400 and any other failure a 500, and both contacts are kept."""
        contact = AccountContact.objects.create(
            account=self.account,
            email=f"errors-{self.hash_suffix}@example.com",
            first_name="Delete",
            last_name="Errors",
            welcomed=True,
        )
        self.addCleanup(AccountContact.objects.filter(pk=contact.pk).delete)
        user_contact, _ = AccountContact.objects.get_or_create(
            account=self.account, email=self.admin_user.email, defaults={"welcomed": True}
        )
        self.addCleanup(AccountContact.objects.filter(pk=user_contact.pk).delete)
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_view])
        url = reverse(reverse_name, args=[str(contact.id)])  # type: ignore

        send = partial(self.client.delete, url)  # type: ignore[union-attr]
        assert_reports_errors(self, send, raising(AccountContact, "delete"))
        self.assertTrue(AccountContact.objects.filter(pk=contact.pk).exists())
        self.assertTrue(AccountContact.objects.filter(pk=user_contact.pk).exists())

    def test_account_contact_requires_superuser(self):
        """Test that a user who isn't a superuser can neither read nor delete a contact."""
        user, account, user_profile = mortal_user_factory()
        contact = AccountContact.objects.create(
            account=self.account,
            email=f"protected-{self.hash_suffix}@example.com",
            first_name="Protected",
            last_name="Contact",
            welcomed=True,
        )
        client = Client()
        client.force_login(user)
        reverse_name = ":".join([self.namespace, AccountAPINamespaces.account_contact_view])
        url = reverse(reverse_name, args=[str(contact.id)])  # type: ignore
        try:
            get_response = client.get(url)
            delete_response = client.delete(url)

            self.assertEqual(get_response.status_code, HTTPStatus.FORBIDDEN)
            self.assertEqual(delete_response.status_code, HTTPStatus.FORBIDDEN)
            self.assertTrue(AccountContact.objects.filter(pk=contact.pk).exists())
        finally:
            client.logout()
            contact.delete()
            factory_account_teardown(user=user, account=account, user_profile=user_profile)

    def test_account_users_view(self):
        """A superuser gets the list of users."""

        reverse_name = ":".join([self.namespace, AccountAPINamespaces.user_list_view])
        response = self.client.get(reverse(reverse_name))  # type: ignore

        redirect_url = response.get("Location")
        msg = response.content.decode("utf-8") if redirect_url is None else redirect_url
        self.assertEqual(response.status_code, HTTPStatus.OK, msg=msg)

        json_data = response.json()
        self.assertIsInstance(json_data, list)
        for user in json_data:
            if user.get("username") == self.admin_user.username:
                self.assertEqual(user.get("email"), self.admin_user.email)
                break

    def test_account_users_index_view(self):
        """A superuser gets one user."""

        reverse_name = ":".join([self.namespace, AccountAPINamespaces.user_view])
        response = self.client.get(reverse(reverse_name, args=[str(self.admin_user.id)]))  # type: ignore

        redirect_url = response.get("Location")
        msg = response.content.decode("utf-8") if redirect_url is None else redirect_url
        self.assertEqual(response.status_code, HTTPStatus.OK, msg=msg)

        json_data = response.json()
        logger.info("test_account_users_index_view json_data: %s", json_data)
        self.assertIsInstance(json_data, dict)
        self.assertEqual(json_data.get("email"), self.admin_user.email)
        self.assertEqual(json_data.get("username"), self.admin_user.username)
