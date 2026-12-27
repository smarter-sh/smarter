"""
Test adding users to accounts, and removing them, on the Users page.

The module covers ``smarter.apps.core.account.api.web.user_accounts`` and
``smarter.apps.core.account.membership.leave_account``. No email is sent, because the account contact's welcome email is
patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.core.management import CommandError
from django.db.models import ProtectedError
from django.urls import reverse

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.api.web import user_accounts
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.membership import leave_account
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.secret.models import Secret
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .base_classes import TestUserEditorBase


class TestUserAccounts(TestUserEditorBase):
    """
    Test who may add a user to an account or remove them from it, and what a removal deletes.

    Staff change the membership of the ordinary users of their own accounts, and never their own. Removing a user
    deletes the resources that they own in that account only if the request confirms it, and is refused while another
    user's resource depends on one of them. Users and accounts come from
    :class:`~smarter.apps.core.account.api.web.tests.base_classes.TestUserEditorBase`; :meth:`secret` creates a resource
    to delete, and :meth:`change` sends the request.
    """

    def setUp(self):
        super().setUp()
        names = AccountApiWebReverseNames
        self.accounts_url = reverse(f"{names.namespace}:{names.user_accounts}")

    def profile(self, user: User, account: Account) -> UserProfile:
        """Return a user's profile in an account."""
        return UserProfile.objects.get(user=user, account=account)

    def belongs(self, user: User, account: Account) -> bool:
        """Return whether a user belongs to an account."""
        return UserProfile.objects.filter(user=user, account=account).exists()

    def secret(self, user: User, account: Account) -> Secret:
        """Create a Secret that a user owns in an account, and that is deleted with their profile."""
        return Secret.objects.create(
            user_profile=self.profile(user, account), name=f"{self.prefix}_key", encrypted_value=Secret.encrypt("v")
        )

    def leaving(self, user: User, account: Account, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Return what removing a user from an account would do."""
        params = {"user": str(user.pk), "account": str(account.account_number)}
        response = self.client.get(self.accounts_url, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def change(
        self, action: str, user: User, account: Account, status: int = HTTPStatus.OK, delete_owned: bool = False
    ) -> SmarterDictType:
        """Add a user to an account, or remove them, and return the response's JSON."""
        body = {
            "id": user.pk,
            "accountNumber": str(account.account_number),
            "action": action,
            "deleteOwned": delete_owned,
            "shownAccountNumber": str(self.account.account_number),
        }
        response = self.client.post(self.accounts_url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def test_lists_every_account_with_its_status(self):
        """A superuser sees every account of a user, and whether each is active."""
        Account.objects.filter(pk=self.other_account.pk).update(is_active=False)
        self.client.force_login(self.admin_user)
        detail = self.get(self.grace)
        statuses = {account["accountNumber"]: account["isActive"] for account in detail["accounts"]}
        expected = {str(self.account.account_number): True, str(self.other_account.account_number): False}
        self.assertEqual(statuses, expected)
        self.assertTrue(detail["canAddAccounts"])
        self.assertTrue(detail["canRemoveAccounts"])

    def test_who_may_add_and_remove(self):
        """Staff may for ordinary users of their accounts only, and not for themselves."""
        detail = self.get(self.ada)
        # she is in both of the staff user's accounts already.
        self.assertFalse(detail["canAddAccounts"])
        self.assertTrue(detail["canRemoveAccounts"])
        for user in (self.grace, self.alan, self.staff_user):
            self.assertFalse(self.get(user)["canRemoveAccounts"])
        for user in (self.grace, self.alan, self.edsger):
            self.leaving(user, self.account, HTTPStatus.NOT_FOUND)
            self.change("add", user, self.second_account, HTTPStatus.NOT_FOUND)
            self.change("remove", user, self.account, HTTPStatus.NOT_FOUND)
        errors = self.change("remove", self.staff_user, self.second_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("You can't remove", errors["detail"])
        errors = self.change("add", self.ada, self.other_account, HTTPStatus.NOT_FOUND)
        self.assertIn("don't administer", errors["detail"])
        self.leaving(self.ada, self.other_account, HTTPStatus.NOT_FOUND)
        self.client.force_login(self.ada)
        self.leaving(self.ada, self.account, HTTPStatus.FORBIDDEN)
        self.change("remove", self.ada, self.account, HTTPStatus.FORBIDDEN)

    def test_invalid_requests(self):
        self.assertEqual(self.accounts_url, "/api/web/account/user-accounts/")
        response = self.client.get(self.accounts_url, {"user": "x"})
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        response = self.client.post(self.accounts_url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_add(self):
        """The user keeps their settings in the account that the page shows, and is welcomed to the new one."""
        self.client.force_login(self.admin_user)
        detail = self.change("add", self.ada, self.other_account)
        self.assertTrue(self.belongs(self.ada, self.other_account))
        self.assertEqual(len(detail["accounts"]), 3)
        self.assertEqual(detail["account"]["accountNumber"], self.account.account_number)
        self.send_welcome_email.assert_called_once()
        self.ada.refresh_from_db()
        self.assertEqual((self.ada.first_name, self.ada.is_staff), ("Ada", False))
        errors = self.change("add", self.ada, self.other_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("already in this account", errors["detail"])

    def test_refuses_to_add(self):
        """An inactive user, one without an address, and one whom the command refuses, aren't added."""
        self.client.force_login(self.admin_user)
        with patch.object(user_accounts, "run_create_user", side_effect=CommandError("ada")):
            errors = self.change("add", self.ada, self.other_account, HTTPStatus.BAD_REQUEST)
        self.assertEqual(errors["detail"], "The user could not be added to this account.")
        User.objects.filter(pk=self.ada.pk).update(email="")
        errors = self.change("add", self.ada, self.other_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("no email address", errors["detail"])
        User.objects.filter(pk=self.ada.pk).update(is_active=False)
        errors = self.change("add", self.ada, self.other_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("inactive", errors["detail"])
        self.assertFalse(self.belongs(self.ada, self.other_account))

    def test_remove(self):
        """What the user owns in the account is deleted only if the request confirms it; their other account is kept."""
        kept = self.secret(self.ada, self.account)
        self.secret(self.ada, self.second_account)
        leaving = self.leaving(self.ada, self.second_account)
        self.assertEqual(leaving, {"refusal": "", "owned": [{"name": "Secrets", "count": 1}]})
        errors = self.change("remove", self.ada, self.second_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("would be deleted", errors["detail"])
        self.assertTrue(self.belongs(self.ada, self.second_account))

        with patch.object(leave_account, "account_left") as account_left:
            detail = self.change("remove", self.ada, self.second_account, delete_owned=True)
        account_left.send.assert_called_once_with(
            sender=UserProfile, user_id=self.ada.pk, account_id=self.second_account.pk
        )
        self.assertFalse(self.belongs(self.ada, self.second_account))
        self.assertEqual([account["accountNumber"] for account in detail["accounts"]], [self.account.account_number])
        self.assertFalse(detail["canRemoveAccounts"])
        secrets = Secret.objects.filter(name=f"{self.prefix}_key")
        self.assertEqual([secret.pk for secret in secrets], [kept.pk])
        contacts = AccountContact.objects.filter(email=self.ada.email)
        self.assertEqual([contact.account for contact in contacts], [self.account])
        # it is their only account now.
        errors = self.change("remove", self.ada, self.account, HTTPStatus.BAD_REQUEST, delete_owned=True)
        self.assertIn("You can't remove", errors["detail"])
        self.client.force_login(self.admin_user)
        errors = self.change("remove", self.ada, self.second_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("isn't in this account", errors["detail"])

    def test_the_primary_contact(self):
        """The account's oldest other contact, if there is one, becomes the primary contact."""
        contacts = AccountContact.objects.filter(account=self.second_account)
        self.assertEqual(contacts.get(is_primary=True).email, self.staff_user.email)
        self.client.force_login(self.admin_user)
        self.change("remove", self.staff_user, self.second_account)
        self.assertEqual(contacts.get(is_primary=True).email, self.ada.email)
        self.change("remove", self.ada, self.second_account)
        self.assertFalse(contacts.exists())

    def test_a_user_without_a_contact(self):
        AccountContact.objects.filter(email=self.ada.email).delete()
        leave_account.remove_contact(self.profile(self.ada, self.account))
        self.ada.email = ""
        profile = UserProfile(user=self.ada, account=self.account)
        leave_account.remove_contact(profile)
        self.assertTrue(AccountContact.objects.filter(account=self.account).exists())

    def test_what_others_use_is_in_the_way(self):
        """A removal is refused while another user's connection uses the user's Secret, but not for their own."""
        secret = self.secret(self.ada, self.second_account)
        own = ApiConnection.objects.create(
            user_profile=self.profile(self.ada, self.second_account),
            name=f"{self.prefix}_own",
            base_url="https://api.example.com/",
            api_key=secret,
        )
        self.assertEqual(self.leaving(self.ada, self.second_account)["refusal"], "")
        other = ApiConnection.objects.create(
            user_profile=self.profile(self.staff_user, self.second_account),
            name=f"{self.prefix}_other",
            base_url="https://api.example.com/",
            api_key=secret,
        )
        errors = self.change("remove", self.ada, self.second_account, HTTPStatus.BAD_REQUEST, delete_owned=True)
        self.assertIn(f"Secret {secret.name}", errors["detail"])
        self.assertTrue(self.belongs(self.ada, self.second_account))
        other.delete()
        self.change("remove", self.ada, self.second_account, delete_owned=True)
        self.assertFalse(ApiConnection.objects.filter(pk=own.pk).exists())

    def test_what_runs_in_the_cloud_is_in_the_way(self):
        """A Vectorstore prevents the removal, because deleting its row would leave its database running."""
        vectorstore = VectorstoreMeta.objects.create(
            user_profile=self.profile(self.ada, self.second_account), name=f"{self.prefix}_docs"
        )
        errors = self.change("remove", self.ada, self.second_account, HTTPStatus.BAD_REQUEST, delete_owned=True)
        self.assertIn(f"Vectorstore {vectorstore.name}", errors["detail"])
        self.assertTrue(VectorstoreMeta.objects.filter(pk=vectorstore.pk).exists())
        vectorstore.delete()

    def test_a_vectorsearch_and_its_secret(self):
        """The database protects the Secret from being deleted before the Vectorsearch that uses it."""
        vectorstore = VectorstoreMeta.objects.create(
            user_profile=self.profile(self.staff_user, self.second_account), name=f"{self.prefix}_docs"
        )
        self.addCleanup(vectorstore.delete)
        Vectorsearch.objects.create(
            user_profile=self.profile(self.ada, self.second_account),
            name=f"{self.prefix}_search",
            vectorstore=vectorstore,
            auth_secret=self.secret(self.ada, self.second_account),
        )
        self.change("remove", self.ada, self.second_account, delete_owned=True)
        self.assertFalse(Vectorsearch.objects.filter(name=f"{self.prefix}_search").exists())

    def test_protected_by_something_else(self):
        """The database refuses to delete what the checks don't cover, and nothing is deleted."""
        with patch.object(user_accounts, "leave_account", side_effect=ProtectedError("secret", set())):
            errors = self.change("remove", self.ada, self.second_account, HTTPStatus.BAD_REQUEST)
        self.assertIn("Something else uses", errors["detail"])
        self.assertTrue(self.belongs(self.ada, self.second_account))

    def test_a_long_refusal(self):
        """Only the first few resources are named."""
        names = [f"Secret {number:02}" for number in range(12)]
        message = user_accounts.in_the_way_message(names)
        self.assertIn("Secret 09, ...", message)
        self.assertNotIn("Secret 10", message)

    def test_a_kind_without_a_broker(self):
        profile = self.profile(self.ada, self.account)
        self.assertFalse(leave_account.is_in_the_way("Nothing", self.secret(self.ada, self.account), profile))
