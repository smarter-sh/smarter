"""
Test the Users page's api: :mod:`smarter.apps.account.api.web.user_editor`.

No email is sent: the account contact's welcome email is patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.db import IntegrityError
from django.test import Client
from django.urls import reverse

from smarter.apps.account.api.web import user_editor
from smarter.apps.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.account.urls import AccountReverseNames
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.resource_views import assert_console_page

PASSWORD = "Corr3ct-horse-battery"


class TestUserEditor(TestAccountMixin):
    """
    A staff user of two accounts opens and changes users.

    Ada is an ordinary user of both. Grace is also in another account, Alan is staff, and Edsger is only in the other.
    """

    other_account: Account
    second_account: Account
    staff_user: User
    ada: User
    grace: User
    alan: User
    edsger: User

    def setUp(self):
        super().setUp()
        self.prefix = f"test_edit_{self.hash_suffix}"
        welcome = patch.object(AccountContact, "send_welcome_email")
        self.send_welcome_email = welcome.start()
        self.addCleanup(welcome.stop)
        self.second_account = Account.objects.create(company_name=f"TestUserEditor_Second_{self.hash_suffix}")
        self.other_account = Account.objects.create(company_name=f"TestUserEditor_Other_{self.hash_suffix}")
        self.addCleanup(self.delete_fixtures)
        both = [self.account, self.second_account]
        self.staff_user = self.create("staff", "Sophie", both, is_staff=True)
        self.ada = self.create("ada", "Ada", both)
        self.grace = self.create("grace", "Grace", [self.account, self.other_account])
        self.alan = self.create("alan", "Alan", [self.account], is_staff=True)
        self.edsger = self.create("edsger", "Edsger", [self.other_account])
        self.send_welcome_email.reset_mock()
        names = AccountApiWebReverseNames
        self.url = reverse(f"{names.namespace}:{names.user_editor}")
        self.find_url = reverse(f"{names.namespace}:{names.find_users}")
        self.client = Client()
        self.client.force_login(self.staff_user)

    def create(self, suffix: str, first_name: str, accounts: list[Account], **fields) -> User:
        """Create a user of some accounts."""
        username = f"{self.prefix}_{suffix}"
        user = User.objects.create_user(
            username, email=f"{username}@example.com", first_name=first_name, last_name="Tester", **fields
        )
        for account in accounts:
            UserProfile.objects.create(user=user, account=account)
        return user

    def delete_fixtures(self):
        """Delete the users, their contacts and the accounts."""
        AccountContact.objects.filter(email__startswith=self.prefix).delete()
        User.objects.filter(username__startswith=self.prefix).delete()
        self.second_account.delete()
        self.other_account.delete()

    def get(self, user: User | None = None, status: int = HTTPStatus.OK, **params) -> SmarterDictType:
        """Get a user, or the signed-in one, and return the response's JSON."""
        if user is not None:
            params["user"] = user.pk
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def post(self, body: SmarterDictType, status: int) -> SmarterDictType:
        """Post a body, and return the response's JSON."""
        response = self.client.post(self.url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def save(
        self, user: User, account: Account | None = None, status: int = HTTPStatus.OK, **changes
    ) -> SmarterDictType:
        """Open a user, change them as the page does, and return the response's JSON."""
        account = account or self.account
        detail = self.get(user, account=account.account_number)
        values = {**detail["user"], **changes}
        number = detail["account"]["accountNumber"] if detail["account"] else ""
        retval = self.post({"id": user.pk, "accountNumber": number, "user": values}, status)
        user.refresh_from_db()
        return retval

    def assert_refused(self, user: User, message: str, **changes):
        """A change is refused with a message, and nothing is saved."""
        before = User.objects.filter(pk=user.pk).values().get()
        errors = self.save(user, status=HTTPStatus.BAD_REQUEST, **changes)
        self.assertIn(message, errors["detail"])
        self.assertEqual(User.objects.filter(pk=user.pk).values().get(), before)

    def find(self, text: str) -> list[int]:
        """The ids of the users that the page suggests for some text."""
        response = self.client.post(self.find_url, data=json.dumps({"text": text}), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        return [user["id"] for user in json.loads(response.content)["users"]]

    def test_page(self):
        """The page is the console's."""
        url = reverse(f"{AccountReverseNames.namespace}:{AccountReverseNames.users}")
        self.assertEqual(url, "/account/users/")
        assert_console_page(self, url)

    def test_find(self):
        """Staff find the users of their accounts, by any part of their names and addresses, and nobody else."""
        self.assertEqual(self.find_url, "/api/web/account/find-users/")
        members = [self.ada.pk, self.alan.pk, self.grace.pk, self.staff_user.pk]
        self.assertEqual(self.find(self.prefix), members)
        self.assertEqual(self.find(f"ada {self.prefix} TESTER"), [self.ada.pk])
        self.assertEqual(self.find(f"{self.prefix}_edsger"), [])
        with patch.object(user_editor, "MAX_FOUND_USERS", 2):
            self.assertEqual(self.find(self.prefix), members[:2])
        self.client.force_login(self.admin_user)
        self.assertEqual(self.find(f"{self.prefix}_edsger"), [self.edsger.pk])

    def test_only_staff(self):
        """An ordinary user is refused everything, and a visitor is sent to sign in."""
        body = {"text": ""}
        response = self.client.post(self.find_url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
        self.client.force_login(self.ada)
        self.get(status=HTTPStatus.FORBIDDEN)
        self.post({}, HTTPStatus.FORBIDDEN)
        response = self.client.post(self.find_url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FOUND)

    def test_opens_the_signed_in_user(self):
        """Without an id, the page opens the user's own, whose role and activity they can't change."""
        self.assertEqual(self.url, "/api/web/account/user-editor/")
        detail = self.get()
        self.assertEqual(detail["id"], self.staff_user.pk)
        self.assertTrue(detail["isSelf"])
        self.assertEqual(detail["user"]["role"], "staff")
        self.assertEqual(detail["user"]["password"], "")
        locked = ["isAccountAdmin", "isActive", "isTest", "role", "username"]
        self.assertEqual(detail["lockedFields"], locked)
        # the account that the console acts as is the newest profile's.
        self.assertEqual(detail["account"]["accountNumber"], self.second_account.account_number)
        self.assertEqual(len(detail["accounts"]), 2)
        self.assert_refused(self.staff_user, "You can't change some", role="superuser")
        self.assert_refused(self.staff_user, "You can't change some", isActive=False)

    def test_who_staff_may_change(self):
        """Staff change an ordinary user of their accounts only.

        Others are read-only, or not found.
        """
        detail = self.get(self.ada)
        self.assertEqual(detail["lockedFields"], ["username"])
        self.assertFalse(detail["canMakeSuperuser"])
        for user in (self.grace, self.alan):
            detail = self.get(user)
            self.assertEqual(len(detail["lockedFields"]), 10)
            self.assert_refused(user, "You can't change some", email=f"{self.prefix}_thief@example.com")
            self.assert_refused(user, "You can't change some", password=PASSWORD)
        # nor does the page say which other account Grace is in.
        detail = self.get(self.grace, account=self.other_account.account_number)
        self.assertEqual(detail["account"]["accountNumber"], self.account.account_number)
        self.assertNotIn(str(self.other_account.account_number), json.dumps(detail))
        self.get(self.edsger, status=HTTPStatus.NOT_FOUND)
        self.assertEqual(self.client.get(self.url, {"user": "x"}).status_code, HTTPStatus.NOT_FOUND)
        values = self.get(self.ada)["user"]
        self.post({"id": self.edsger.pk, "accountNumber": "", "user": values}, HTTPStatus.NOT_FOUND)
        other = {"id": self.ada.pk, "accountNumber": self.other_account.account_number, "user": values}
        self.post(other, HTTPStatus.NOT_FOUND)

    def test_change_a_person(self):
        """A new address and name reach the user's contacts in each account, and nobody is welcomed again."""
        email = f"{self.prefix}_countess@example.com"
        detail = self.save(self.ada, email=f" {email} ", lastName="Lovelace")
        self.assertEqual(detail["user"]["email"], email)
        self.assertEqual(self.ada.email, email)
        contacts = AccountContact.objects.filter(email=email, last_name="Lovelace")
        self.assertEqual(contacts.count(), 2)
        self.assertFalse(AccountContact.objects.filter(email=f"{self.prefix}_ada@example.com").exists())
        self.send_welcome_email.assert_not_called()

    def test_a_contact_that_has_the_new_address(self):
        """An account may know the new address already.

        Then the old contact keeps its own, and gets the name.
        """
        email = f"{self.prefix}_known@example.com"
        AccountContact.objects.create(account=self.account, email=email, first_name="Known", last_name="Contact")
        self.save(self.ada, email=email, firstName="Augusta")
        old = AccountContact.objects.get(account=self.account, email=f"{self.prefix}_ada@example.com")
        self.assertEqual(old.first_name, "Augusta")
        self.assertTrue(AccountContact.objects.filter(account=self.second_account, email=email).exists())

    def test_a_user_without_contacts(self):
        AccountContact.objects.filter(email=self.ada.email).delete()
        self.save(self.ada, firstName="Augusta")
        User.objects.filter(pk=self.ada.pk).update(email="")
        self.save(self.ada, email=f"{self.prefix}_new@example.com")
        self.assertEqual(self.ada.email, f"{self.prefix}_new@example.com")
        self.assertFalse(AccountContact.objects.filter(email=self.ada.email).exists())

    def test_invalid_values(self):
        self.assert_refused(self.ada, "Enter an email address, a first name", firstName=" ")
        self.assert_refused(self.ada, "email address", email="not an email")
        self.assert_refused(self.ada, "belongs to another user", email=self.edsger.email.upper())
        self.assert_refused(self.ada, "150 characters", lastName="x" * 151)
        self.assert_refused(self.ada, "too common", password="password")
        self.assert_refused(self.ada, "Only a superuser", role="superuser")
        self.assert_refused(self.ada, "Invalid request.", language="xx")
        self.assert_refused(self.ada, "You can't change some", username="countess")
        self.post({"id": self.ada.pk}, HTTPStatus.BAD_REQUEST)
        with patch.object(user_editor.SmarterValidator, "is_valid_email", return_value=False):
            self.assert_refused(self.ada, "The email address isn't valid.", email=f"{self.prefix}_x@example.com")
        with patch.object(User, "save", side_effect=IntegrityError):
            self.assert_refused(self.ada, "The user could not be saved.", firstName="Augusta")

    def test_role_activity_and_password(self):
        """Staff may make an ordinary user staff, after which only a superuser changes them."""
        self.save(self.ada, isActive=False)
        self.assertFalse(self.ada.is_active)
        with patch.object(user_editor, "logger") as logger:
            detail = self.save(self.ada, isActive=True, password=PASSWORD)
        self.assertNotIn(PASSWORD, json.dumps(detail))
        logger.info.assert_called_once()
        self.assertNotIn(PASSWORD, str(logger.mock_calls))
        self.assertTrue(self.ada.check_password(PASSWORD))
        detail = self.save(self.ada, role="staff")
        self.assertTrue(self.ada.is_staff)
        self.assertIn("email", detail["lockedFields"])
        self.client.force_login(self.admin_user)
        self.save(self.ada, role="superuser")
        self.assertTrue(self.ada.is_superuser and self.ada.is_staff)
        self.save(self.ada, role="user")
        self.assertFalse(self.ada.is_superuser or self.ada.is_staff)

    def test_own_password(self):
        """The user's own new password doesn't end their session."""
        self.save(self.staff_user, password=PASSWORD)
        self.assertTrue(self.staff_user.check_password(PASSWORD))
        self.assertEqual(self.get()["id"], self.staff_user.pk)

    def test_place_in_an_account(self):
        """The language, Account admin and Test user are about the one account."""
        self.save(self.ada, account=self.second_account, language="es", isAccountAdmin=True, isTest=True)
        profile = UserProfile.objects.get(user=self.ada, account=self.second_account)
        self.assertEqual((profile.language, profile.is_account_admin, profile.is_test), ("es", True, True))
        self.assertTrue(AccountContact.objects.get(account=self.second_account, email=self.ada.email).is_test)
        profile = UserProfile.objects.get(user=self.ada, account=self.account)
        self.assertEqual((profile.language, profile.is_account_admin, profile.is_test), ("en", False, False))
        self.send_welcome_email.assert_not_called()

    def test_nothing_changed(self):
        with patch.object(User, "save") as save:
            self.save(self.ada)
        save.assert_not_called()

    def test_a_user_without_an_account(self):
        """A superuser changes a user who has no account, except what is about one."""
        single = self.create("single", "Solo", [])
        self.client.force_login(self.admin_user)
        detail = self.save(single, firstName="Alone")
        self.assertIsNone(detail["account"])
        self.assertEqual(detail["lockedFields"], ["isAccountAdmin", "isTest", "language", "username"])
        self.assertEqual(single.first_name, "Alone")

    def test_choose_profile(self):
        """The first profile is shown if the one that the console acts as isn't among those that may be."""
        profiles = user_editor.visible_profiles(self.grace, self.staff_user)
        self.assertEqual(user_editor.choose_profile(profiles, self.grace, ""), profiles[0])
        with patch.object(UserProfile, "get_cached_object", side_effect=UserProfile.DoesNotExist):
            self.assertEqual(user_editor.choose_profile(profiles, self.grace, ""), profiles[0])
