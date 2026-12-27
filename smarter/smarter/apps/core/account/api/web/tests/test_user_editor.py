"""
Test the Users page's API, :mod:`smarter.apps.core.account.api.web.user_editor`.

No email is sent, because the account contact's welcome email is patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.db import IntegrityError
from django.urls import reverse

from smarter.apps.core.account.api.web import user_editor
from smarter.apps.core.account.models import AccountContact, User, UserProfile
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.lib import json
from smarter.tests.resource_views import assert_console_page

from .base_classes import TestUserEditorBase

PASSWORD = "Corr3ct-horse-battery"


class TestUserEditor(TestUserEditorBase):
    """
    Test who may find, open and change a user on the Users page, and which changes are refused.

    Staff change the ordinary users of their own accounts; other users are read-only to them, or not found. Staff can't
    change their own role or whether they are active, and the platform always keeps an active superuser. The users come
    from :class:`~smarter.apps.core.account.api.web.tests.base_classes.TestUserEditorBase`, which signs in the staff
    user. :meth:`assert_refused` checks that a change was refused and nothing was saved.
    """

    def assert_refused(self, user: User, message: str, **changes):
        """A change is refused with a message, and nothing is saved."""
        before = User.objects.filter(pk=user.pk).values().get()
        errors = self.save(user, status=HTTPStatus.BAD_REQUEST, **changes)
        self.assertIn(message, errors["detail"])
        self.assertEqual(User.objects.filter(pk=user.pk).values().get(), before)

    def find(self, text: str) -> list[int]:
        """Return the ids of the users that the page suggests for some text."""
        response = self.client.post(self.find_url, data=json.dumps({"text": text}), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        return [user["id"] for user in json.loads(response.content)["users"]]

    def test_page(self):
        """The page is the console's."""
        url = reverse(f"{AccountReverseNames.namespace}:{AccountReverseNames.users}")
        self.assertEqual(url, "/account/users/")
        assert_console_page(self, url)

    def test_find(self):
        """Staff find the users of their accounts, by any part of their names and addresses, and no other users."""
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
        """Staff change only an ordinary user of their accounts; other users are read-only, or not found."""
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
        """A new address and name are saved to the user's contacts in each account, without another welcome email."""
        email = f"{self.prefix}_countess@example.com"
        detail = self.save(self.ada, email=f" {email} ", lastName="Lovelace")
        self.assertEqual(detail["user"]["email"], email)
        self.assertEqual(self.ada.email, email)
        contacts = AccountContact.objects.filter(email=email, last_name="Lovelace")
        self.assertEqual(contacts.count(), 2)
        self.assertFalse(AccountContact.objects.filter(email=f"{self.prefix}_ada@example.com").exists())
        self.send_welcome_email.assert_not_called()

    def test_a_contact_that_has_the_new_address(self):
        """If the account has a contact with the new address, the old contact keeps its own and gets the name."""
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

    def test_a_superuser_changes_themselves(self):
        """A superuser may change all but their own username, and the platform keeps an active superuser."""
        boss = self.create("boss", "Barbara", [self.account], is_staff=True, is_superuser=True)
        self.client.force_login(boss)
        detail = self.save(boss, isAccountAdmin=True)
        self.assertEqual(detail["lockedFields"], ["username"])
        self.assertTrue(detail["user"]["isAccountAdmin"])
        nobody = User.objects.none()
        with patch.object(user_editor.User.objects, "filter", return_value=nobody):
            for values in ({"is_superuser": False}, {"is_active": False}):
                changed = User(pk=boss.pk, **{"is_superuser": True, **values})
                with self.assertRaisesRegex(user_editor.UserRefusedError, "only active superuser"):
                    user_editor.check_superuser_remains(changed)
        # there are others, e.g. the fixtures' admin.
        detail = self.save(boss, role="staff")
        self.assertTrue(boss.is_staff and not boss.is_superuser)
        self.assertFalse(detail["canMakeSuperuser"])
        self.assertIn("role", detail["lockedFields"])

    def test_the_only_superuser_stays(self):
        """A refused change is not saved."""
        boss = self.create("boss", "Barbara", [self.account], is_staff=True, is_superuser=True)
        self.client.force_login(boss)
        refusal = user_editor.UserRefusedError("the only one")
        with patch.object(user_editor, "check_superuser_remains", side_effect=refusal) as check:
            self.assert_refused(boss, "the only one", isActive=False)
            self.assert_refused(boss, "the only one", role="user")
        self.assertEqual(check.call_count, 2)

    def test_own_password(self):
        """The user's own new password doesn't end their session."""
        self.save(self.staff_user, password=PASSWORD)
        self.assertTrue(self.staff_user.check_password(PASSWORD))
        self.assertEqual(self.get()["id"], self.staff_user.pk)

    def test_place_in_an_account(self):
        """The language, Account admin and Test user settings apply to one account."""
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
        """A superuser may change a user who has no account, except for the settings that apply to an account."""
        single = self.create("single", "Solo", [])
        self.client.force_login(self.admin_user)
        detail = self.save(single, firstName="Alone")
        self.assertIsNone(detail["account"])
        self.assertEqual(detail["lockedFields"], ["isAccountAdmin", "isTest", "language", "username"])
        self.assertEqual(single.first_name, "Alone")

    def test_choose_profile(self):
        """The first profile is shown if the console's current profile isn't one that the user may see."""
        profiles = user_editor.visible_profiles(self.grace, self.staff_user)
        self.assertEqual(user_editor.choose_profile(profiles, self.grace, ""), profiles[0])
        with patch.object(UserProfile, "get_cached_object", side_effect=UserProfile.DoesNotExist):
            self.assertEqual(user_editor.choose_profile(profiles, self.grace, ""), profiles[0])
