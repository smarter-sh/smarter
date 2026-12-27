"""
Test the Account page's API, :mod:`smarter.apps.core.account.api.web.account_editor`.

No email is sent, because the account contact's welcome email is patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.db import IntegrityError
from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web import account_editor
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.tests.resource_views import assert_console_page


class TestAccountEditor(TestAccountMixin):
    """
    Test who may open and change an account on the Account page, and which changes are refused.

    A staff user changes an account that they belong to if they also belong to one above it. Staff of an account above
    who don't belong to it change only whether it uses shared resources, and only superusers change an account's parent
    or whether it is active. A refused change saves nothing. For each test, :meth:`setUp` creates a company, a
    department under it and a team under the department, and a separate company, the stranger. Three staff users belong
    to them:

    - ``staff_user``: to the department and to the team below it;
    - ``own_user``: to the team only;
    - ``company_user``: to the company only.

    :meth:`save` opens an account and posts it back with changes, as the page does, and :meth:`assert_refused` checks
    that a change was refused and nothing was saved.
    """

    staff_user: User
    own_user: User
    company_user: User
    root: Account
    company: Account
    department: Account
    team: Account
    stranger: Account
    prefix: str

    def setUp(self):
        super().setUp()
        self.prefix = f"TestEdit_{self.hash_suffix}"
        self.root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.company = Account.objects.create(company_name=f"{self.prefix} Company")
        self.department = Account.objects.create(company_name=f"{self.prefix} Department", parent=self.company)
        self.team = Account.objects.create(company_name=f"{self.prefix} Team", parent=self.department)
        self.stranger = Account.objects.create(company_name=f"{self.prefix} Stranger")
        self.addCleanup(self.delete_fixtures)
        self.staff_user = self.create_staff("editor", self.department, self.team)
        self.own_user = self.create_staff("own", self.team)
        self.company_user = self.create_staff("company", self.company)
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.account_editor}")
        self.client = Client()
        self.client.force_login(self.staff_user)

    def create_staff(self, name: str, *accounts: Account) -> User:
        """Create a staff user who belongs to some accounts, the last of which is the one that the console acts as."""
        username = f"test_{name}_{self.hash_suffix}"
        with patch.object(AccountContact, "send_welcome_email"):
            user = User.objects.create_user(username, email=f"{username}@example.com", is_staff=True)
            for account in accounts:
                UserProfile.objects.create(user=user, account=account, is_test=True)
        return user

    def delete_fixtures(self):
        """Delete the users and the accounts, whose parents are protected."""
        for user in (self.staff_user, self.own_user, self.company_user):
            AccountContact.objects.filter(email=user.email).delete()
            user.delete()
        accounts = Account.objects.filter(company_name__startswith=self.prefix)
        accounts.update(parent=None, share_scope=None)
        for account in accounts:
            account.delete()

    def get(self, account: Account | None = None, status: int = HTTPStatus.OK) -> SmarterDictType:
        """Get an account, or the user's own, and return the response's JSON."""
        params = {"account": str(account.account_number)} if account else {}
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def save(self, account: Account, status: int = HTTPStatus.OK, **changes) -> SmarterDictType:
        """Open an account, change it as the page does, and return the response's JSON."""
        values = self.get(account)["account"]
        values.update(changes)
        response = self.client.post(self.url, data=json.dumps(values), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        account.refresh_from_db()
        return json.loads(response.content)

    def assert_refused(self, account: Account, message: str, **changes):
        """A change is refused with a message, and nothing is saved."""
        before = Account.objects.filter(pk=account.pk).values().get()
        errors = self.save(account, status=HTTPStatus.BAD_REQUEST, **changes)
        self.assertIn(message, errors["detail"])
        self.assertEqual(Account.objects.filter(pk=account.pk).values().get(), before)

    def test_page(self):
        """The page is the console's."""
        url = reverse(f"{AccountReverseNames.namespace}:{AccountReverseNames.account}")
        self.assertEqual(url, "/account/")
        assert_console_page(self, url)

    def test_opens_the_users_own_account(self):
        """Without a number, the page opens the account that the console acts as, read-only, and names none above it."""
        self.client.force_login(self.own_user)
        self.assertEqual(self.url, "/api/web/account/account-editor/")
        detail = self.get()
        self.assertEqual(detail["account"]["accountNumber"], self.team.account_number)
        self.assertEqual(set(detail["lockedFields"]), set(detail["account"]))
        self.assertIn("your own account", detail["note"])
        # they still administer its users.
        self.assertTrue(detail["canAddUsers"])
        self.assertEqual(detail["account"]["parent"], "")
        self.assertEqual(detail["parentLabel"], "An account that you don't administer")
        text = json.dumps(detail)
        self.assertNotIn(str(self.department.account_number), text)
        self.assertNotIn(str(self.department.company_name), text)

    def test_staff_do_not_change_their_own_account(self):
        """The API refuses the change even though the page never sends such a request."""
        self.client.force_login(self.own_user)
        for changes in ({"city": "Seattle"}, {"shareScope": "self"}, {"useSharedResources": False}):
            self.assert_refused(self.team, "You can't change some of these values.", **changes)
        # the accounts above theirs aren't even found.
        self.get(self.department, status=HTTPStatus.NOT_FOUND)

    def test_staff_of_an_account_far_above(self):
        """They see the accounts below theirs, and change only whether those use shared resources."""
        self.client.force_login(self.company_user)
        for account in (self.department, self.team):
            detail = self.get(account)
            self.assertEqual(set(detail["account"]) - set(detail["lockedFields"]), {"useSharedResources"})
            self.assertIn("you don't belong to it", detail["note"])
            self.assertFalse(detail["canAddUsers"])
            self.assert_refused(account, "You can't change some of these values.", shareScope="self")
            self.assert_refused(account, "You can't change some of these values.", city="Seattle")
            self.assertTrue(self.save(account, useSharedResources=False))
            self.assertFalse(account.use_shared_resources)
        # its parent is one that they may open, so it is named.
        label = f"{self.department.company_name} ({self.department.account_number})"
        self.assertEqual(self.get(self.team)["parentLabel"], label)

    def test_staff_of_the_smarter_account(self):
        """Every account is under the Smarter account, so its staff change none because of that."""
        staff = self.create_staff("root", self.root)
        self.addCleanup(staff.delete)
        self.addCleanup(AccountContact.objects.filter(email=staff.email).delete)
        self.client.force_login(staff)
        self.get(self.team, status=HTTPStatus.NOT_FOUND)
        detail = self.get(self.root)
        self.assertEqual(set(detail["lockedFields"]), set(detail["account"]))

    def test_only_staff_and_only_their_accounts(self):
        self.get(self.stranger, status=HTTPStatus.NOT_FOUND)
        values = self.get(self.team)["account"]
        values["accountNumber"] = self.stranger.account_number
        values["city"] = "Taken"
        response = self.client.post(self.url, data=json.dumps(values), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.client.force_login(self.non_admin_user)
        self.get(status=HTTPStatus.FORBIDDEN)
        response = self.client.post(self.url, data=json.dumps(values), content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FOUND)

    def test_a_user_without_an_account(self):
        with patch.object(UserProfile, "get_cached_object", return_value=None):
            self.assertIsNone(account_editor.current_account(self.staff_user, ""))
        with patch.object(UserProfile, "get_cached_object", side_effect=UserProfile.DoesNotExist):
            self.assertIsNone(account_editor.current_account(self.staff_user, ""))

    def test_invalid_body(self):
        response = self.client.post(self.url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)

    def test_staff_change_details(self):
        """
        Staff of an account and of the one above it change its name, settings, details and sharing.

        Empty values are null.
        """
        self.assertEqual(self.get(self.team)["lockedFields"], ["accountNumber", "isActive", "parent"])
        self.assertEqual(self.get(self.team)["note"], "")
        name = f"{self.prefix} Renamed"
        detail = self.save(
            self.team,
            companyName=f" {name} ",
            country="CA",
            timezone="America/Vancouver",
            currency="",
            city="Vancouver",
            shareScope="self",
            useSharedResources=False,
        )
        self.assertEqual(detail["account"]["companyName"], name)
        self.assertEqual(self.team.company_name, name)
        self.assertEqual(self.team.city, "Vancouver")
        self.assertIsNone(self.team.currency)
        self.assertEqual(self.team.share_scope, self.team)
        self.assertFalse(self.team.use_shared_resources)
        # what the user can't see is as it was.
        self.assertEqual(self.team.parent, self.department)
        self.assertEqual(detail["account"]["shareScope"], "self")
        self.save(self.team, shareScope="")
        self.assertIsNone(self.team.share_scope)

    def test_nothing_changed(self):
        with patch.object(Account, "save") as save:
            self.save(self.team)
        save.assert_not_called()

    def test_old_values_do_not_stand_in_the_way(self):
        """A value that would be refused today is kept, while another is changed."""
        Account.objects.filter(pk=self.team.pk).update(language="Klingon", country="USA")
        self.save(self.team, city="Seattle")
        self.assertEqual(self.team.language, "Klingon")
        self.assertEqual(self.team.city, "Seattle")

    def test_staff_do_not_change_the_parent_or_active(self):
        self.assert_refused(self.team, "You can't change some of these values.", isActive=False)
        self.assert_refused(self.team, "You can't change some of these values.", parent=self.company.account_number)

    def test_invalid_values(self):
        self.assert_refused(self.team, "Enter a company name.", companyName=" ")
        self.assert_refused(self.team, "The company name is too long.", companyName="x" * 256)
        taken = str(self.stranger.company_name).upper()
        self.assert_refused(self.team, "Another account has this company name.", companyName=taken)
        self.assert_refused(self.team, "The time zone isn't", timezone="Mars/Olympus")
        self.assert_refused(self.team, "too long", postalCode="x" * 21)
        self.assert_refused(self.team, "An account can share only with", shareScope=str(self.stranger.account_number))
        self.assert_refused(self.team, "Only a superuser can share", shareScope=SMARTER_ACCOUNT_NUMBER)
        with patch.object(Account, "save", side_effect=IntegrityError):
            self.assert_refused(self.team, "The account could not be saved.", city="Seattle")

    def test_sharing_that_the_user_did_not_choose(self):
        """Staff see that the account shares with an account, but not its name if they don't belong to it."""
        for share_scope, label in (
            (self.company, "Accounts above this one, which you don't administer"),
            (self.root, "Every account on the platform"),
        ):
            Account.objects.filter(pk=self.team.pk).update(share_scope=share_scope)
            detail = self.get(self.team)
            self.assertEqual(detail["account"]["shareScope"], account_editor.SHARE_UNCHANGED)
            self.assertEqual(detail["shareScopeLabel"], label)
            # another change keeps it.
            self.save(self.team, city=f"City {share_scope.pk}")
            self.assertEqual(self.team.share_scope, share_scope)

    def test_parent_and_sharing_that_the_user_knows(self):
        """A staff user who may open the accounts above one sees which they are."""
        Account.objects.filter(pk=self.team.pk).update(share_scope=self.company)
        # they don't belong to the parent, so the page couldn't offer the company.
        self.client.force_login(self.company_user)
        detail = self.get(self.team)
        self.assertEqual(detail["account"]["shareScope"], account_editor.SHARE_UNCHANGED)
        self.assertEqual(detail["shareScopeLabel"], f"Every account under {self.company.company_name}")
        self.client.force_login(self.staff_user)
        with patch.object(AccountContact, "send_welcome_email"):
            UserProfile.objects.create(user=self.staff_user, account=self.company, is_test=True)
        detail = self.get(self.team)
        self.assertEqual(detail["account"]["parent"], self.department.account_number)
        self.assertEqual(detail["parentLabel"], "")
        self.assertEqual(detail["account"]["shareScope"], self.company.account_number)

    def test_superusers_move_accounts(self):
        """A superuser changes the parent, sharing and whether the account is active."""
        self.client.force_login(self.admin_user)
        detail = self.get(self.team)
        self.assertEqual(detail["lockedFields"], ["accountNumber"])
        self.assertEqual(detail["account"]["parent"], self.department.account_number)
        number = str(self.stranger.account_number)
        detail = self.save(self.team, parent=number, shareScope=number, isActive=False)
        self.assertEqual(self.team.parent, self.stranger)
        self.assertEqual(self.team.share_scope, self.stranger)
        self.assertFalse(self.team.is_active)
        self.assertEqual(detail["account"]["shareScope"], number)
        # a top-level account, which shares with everyone.
        detail = self.save(self.team, parent="", shareScope=SMARTER_ACCOUNT_NUMBER)
        self.assertIsNone(self.team.parent)
        self.assertEqual(self.team.share_scope, self.root)
        self.assertEqual(detail["account"]["parent"], "")

    def test_moves_that_are_refused(self):
        self.client.force_login(self.admin_user)
        for parent in (self.company, self.team):
            self.assert_refused(self.company, "An account can't be under itself", parent=str(parent.account_number))
        self.assert_refused(self.team, "doesn't exist", parent="0000-0000-0001")
        # the sharing must still be with an account above it.
        Account.objects.filter(pk=self.team.pk).update(share_scope=self.company)
        self.assert_refused(self.team, "An account can share only with", parent=str(self.stranger.account_number))
        # and so must that of the accounts under it.
        self.assert_refused(self.department, f"{self.prefix} Team", parent=str(self.stranger.account_number))

    def test_the_smarter_account(self):
        """The root of the tree can't be moved, and its sharing can't be changed."""
        self.client.force_login(self.admin_user)
        detail = self.get(self.root)
        locked = ["accountNumber", "isActive", "parent", "shareScope", "useSharedResources"]
        self.assertEqual(detail["lockedFields"], locked)
        self.assert_refused(self.root, "You can't change some of these values.", useSharedResources=False)
        self.assert_refused(self.root, "You can't change some of these values.", shareScope="")
