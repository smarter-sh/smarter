"""
Test the Add New User page's API, :mod:`smarter.apps.core.account.api.web.new_users`.

No email is sent, because the account contact's welcome email and the infrastructure email service are patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.core.management import CommandError
from django.test import Client
from django.urls import reverse
from django.utils.crypto import get_random_string

from smarter.apps.core.account.api.web import administered_accounts, new_users
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.const import MAX_NEW_USERS
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.tests.resource_views import assert_console_page

PASSWORD = "Corr3ct-horse-battery"


class TestNewUsers(TestAccountMixin):
    """
    Test that staff and superusers add users to an account in bulk, and which rows are refused.

    The page first checks the rows and then adds the users, so :meth:`assert_refused` checks that both requests refuse a
    row. Staff add users to the accounts that they belong to only, and only a superuser adds a superuser. A row that
    names an existing user, by both username and email address, adds that user to the account and changes nothing else
    about them. The staff user is signed in, and the class creates a second account to which they don't belong.
    """

    other_account: Account
    staff_user: User

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_account = Account.objects.create(company_name=f"TestAccount_Other_{cls.hash_suffix}")
        with patch.object(AccountContact, "send_welcome_email"):
            cls.staff_user = User.objects.create_user(
                f"test_staff_{cls.hash_suffix}", email=f"test_staff_{cls.hash_suffix}@example.com", is_staff=True
            )
            UserProfile.objects.create(user=cls.staff_user, account=cls.account, is_test=True)

    @classmethod
    def tearDownClass(cls):
        AccountContact.objects.filter(email=cls.staff_user.email).delete()
        cls.staff_user.delete()
        cls.other_account.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.staff_user)
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.new_users}")
        self.prefix = f"test_new_{get_random_string(8).lower()}"
        welcome = patch.object(AccountContact, "send_welcome_email")
        self.send_welcome_email = welcome.start()
        self.addCleanup(welcome.stop)
        email = patch("smarter.apps.core.account.management.commands.create_user.infrastructure")
        self.infrastructure = email.start()
        self.addCleanup(email.stop)
        self.addCleanup(self.delete_new_users)

    def delete_new_users(self):
        """Delete the users that a test added, and their contacts."""
        AccountContact.objects.filter(email__startswith=self.prefix).delete()
        User.objects.filter(username__startswith=self.prefix).delete()

    def row(self, suffix: str = "ada", **overrides) -> SmarterDictType:
        """A row of the page."""
        username = f"{self.prefix}_{suffix}"
        row = {
            "username": username,
            "email": f"{username}@example.com",
            "firstName": "Ada",
            "lastName": "Lovelace",
            "password": "",
            "role": "user",
            "isAccountAdmin": False,
            "isTest": False,
            "sendPasswordEmail": False,
        }
        row.update(overrides)
        return row

    def post(self, *rows, dry_run: bool = False, status: int = HTTPStatus.OK, **overrides) -> SmarterDictType:
        """Post rows, and return the response's JSON."""
        body = {
            "accountNumber": self.account.account_number,
            "language": "en",
            "dryRun": dry_run,
            "users": list(rows),
        }
        body.update(overrides)
        response = self.client.post(self.url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def statuses(self, *rows, **kwargs) -> list[str]:
        """Post rows, and return the status of each."""
        return [result["status"] for result in self.post(*rows, **kwargs)["results"]]

    def assert_refused(self, row: SmarterDictType, message: str, **kwargs):
        """A row is refused with a message, by the check and by the addition, and no user is created."""
        count = User.objects.count()
        for dry_run in (True, False):
            result = self.post(row, dry_run=dry_run, **kwargs)["results"][0]
            self.assertEqual(result["status"], "refused")
            self.assertIn(message, result["message"])
        self.assertEqual(User.objects.count(), count)

    def test_page(self):
        """The page is the console's."""
        url = reverse(f"{AccountReverseNames.namespace}:{AccountReverseNames.add_users}")
        self.assertEqual(url, "/account/users/add/")
        assert_console_page(self, url)

    def test_options(self):
        """The page starts with the user's first account, or with a link's account if they may add users to it."""
        self.assertEqual(self.url, "/api/web/account/new-users/")
        options = json.loads(self.client.get(self.url).content)
        self.assertEqual(options["account"]["accountNumber"], self.account.account_number)
        self.assertNotIn("accounts", options)
        self.assertFalse(options["canAddSuperusers"])
        # the staff user has one account, so there is nothing to choose.
        self.assertFalse(options["canChooseAccount"])
        self.assertEqual(options["maxUsers"], MAX_NEW_USERS)
        link = {"account": str(self.other_account.account_number)}
        options = json.loads(self.client.get(self.url, link).content)
        self.assertEqual(options["account"]["accountNumber"], self.account.account_number)
        self.client.force_login(self.admin_user)
        options = json.loads(self.client.get(self.url).content)
        first = Account.objects.order_by("pk").first()
        assert first is not None
        self.assertEqual(options["account"]["accountNumber"], first.account_number)
        options = json.loads(self.client.get(self.url, link).content)
        self.assertEqual(options["account"]["accountNumber"], self.other_account.account_number)
        self.assertTrue(options["canAddSuperusers"])
        self.assertTrue(options["canChooseAccount"])

    def test_only_staff(self):
        """Any other signed-in user is refused, and a visitor is sent to sign in."""
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FORBIDDEN)
        self.post(self.row(), status=HTTPStatus.FORBIDDEN)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FOUND)
        self.assertFalse(User.objects.filter(username__startswith=self.prefix).exists())

    def test_may_add_users(self):
        self.assertFalse(administered_accounts.may_add_users(None))
        self.assertFalse(administered_accounts.may_add_users(User(is_staff=True, is_active=False)))
        self.assertTrue(administered_accounts.may_add_users(User(is_superuser=True)))

    def test_add_a_class(self):
        """Each user is created with their own role, without the spaces of a spreadsheet's cells."""
        ada = self.row(password=PASSWORD)
        grace = self.row("grace", role="staff", firstName=" Grace ")
        grace["email"] = f" {grace['email']} "
        self.assertEqual(self.statuses(ada, grace, dry_run=True), ["new", "new"])
        self.assertFalse(User.objects.filter(username__startswith=self.prefix).exists())
        response = self.post(ada, grace, language="es")
        self.assertEqual([result["status"] for result in response["results"]], ["created", "created"])
        self.assertNotIn(PASSWORD, json.dumps(response))

        user = User.objects.get(username=ada["username"])
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_staff)
        self.assertEqual(UserProfile.objects.get(user=user, account=self.account).language, "es")
        staff = User.objects.get(username=grace["username"])
        self.assertEqual(staff.email, grace["email"].strip())
        self.assertEqual(staff.first_name, "Grace")
        self.assertTrue(staff.is_staff)
        self.assertFalse(staff.is_superuser)
        # Forgot Password works only for a user who has a usable password.
        self.assertTrue(staff.has_usable_password())
        self.assertEqual(self.send_welcome_email.call_count, 2)
        # adding them again does nothing.
        self.assertEqual(self.statuses(ada, grace), ["member", "member"])

    def test_password_email(self):
        """Only the new users whose row requests it are sent their password, and a check sends no email."""
        emailed = self.row(password=PASSWORD, sendPasswordEmail=True)
        rows = [emailed, self.row("grace", password=PASSWORD)]
        send_email = self.infrastructure.email.send_email
        self.assertEqual(self.statuses(*rows, dry_run=True), ["new", "new"])
        send_email.assert_not_called()
        self.assertEqual(self.statuses(*rows), ["created", "created"])
        send_email.assert_called_once()
        self.assertEqual(send_email.call_args.kwargs["to"], emailed["email"])
        self.assertIn(PASSWORD, send_email.call_args.kwargs["body"])

    def test_one_refusal_does_not_stop_the_others(self):
        rows = [self.row(), self.row("bad", email="not an email"), self.row("grace")]
        self.assertEqual(self.statuses(*rows), ["created", "refused", "created"])

    def test_superusers(self):
        """Only a superuser may add a superuser."""
        row = self.row(role="superuser")
        self.assert_refused(row, "Only a superuser can add a superuser.")
        self.client.force_login(self.admin_user)
        self.assertEqual(self.statuses(row), ["created"])
        self.assertTrue(User.objects.get(username=row["username"]).is_superuser)

    def test_another_account(self):
        """A staff user can't add users to an account that they don't belong to; a superuser can."""
        other = str(self.other_account.account_number)
        self.post(self.row(), status=HTTPStatus.NOT_FOUND, accountNumber=other)
        self.client.force_login(self.admin_user)
        self.assertEqual(self.statuses(self.row(), accountNumber=other), ["created"])

    def test_existing_user_joins_unchanged(self):
        """A user who has both the username and the email address joins the account, and is otherwise unchanged."""
        row = self.row(password=PASSWORD)
        self.client.force_login(self.admin_user)
        self.assertEqual(self.statuses(row, accountNumber=self.other_account.account_number), ["created"])
        self.client.force_login(self.staff_user)
        again = {**row, "firstName": "Changed", "password": "An0ther-long-password"}
        self.assertEqual(self.statuses(again, dry_run=True), ["existing"])
        self.assertEqual(self.statuses(again), ["added"])
        user = User.objects.get(username=row["username"])
        self.assertEqual(user.first_name, "Ada")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(UserProfile.objects.filter(user=user).count(), 2)

    def test_account_admin_and_test_user(self):
        """A row's account admin and test user settings apply to this account only, for new and existing users."""
        plain = self.row("plain")
        admin = self.row("admin", isAccountAdmin=True)
        tester = self.row("tester", isTest=True)
        self.assertEqual(self.statuses(plain, admin, tester), ["created"] * 3)
        profiles = {}
        for row in (plain, admin, tester):
            profiles[row["username"]] = UserProfile.objects.get(user__username=row["username"])
        self.assertFalse(profiles[plain["username"]].is_account_admin)
        self.assertFalse(profiles[plain["username"]].is_test)
        self.assertTrue(profiles[admin["username"]].is_account_admin)
        self.assertFalse(profiles[admin["username"]].user.is_staff)
        self.assertTrue(profiles[tester["username"]].is_test)
        self.assertTrue(AccountContact.objects.get(email=tester["email"]).is_test)

        self.client.force_login(self.admin_user)
        joins = {**plain, "isAccountAdmin": True}
        other = str(self.other_account.account_number)
        self.assertEqual(self.statuses(joins, accountNumber=other), ["added"])
        joined = UserProfile.objects.get(user__username=plain["username"], account=self.other_account)
        self.assertTrue(joined.is_account_admin)
        profiles[plain["username"]].refresh_from_db()
        self.assertFalse(profiles[plain["username"]].is_account_admin)

    def test_existing_user_role(self):
        """A row that gives an existing user a role that they don't have is refused."""
        row = self.row()
        self.assertEqual(self.statuses(row), ["created"])
        self.assert_refused({**row, "role": "staff"}, "their role can't be changed here")
        User.objects.filter(username=row["username"]).update(is_staff=True)
        self.assertEqual(self.statuses({**row, "role": "staff"}), ["member"])
        User.objects.filter(username=row["username"]).update(is_active=False)
        self.assert_refused(row, "This user is inactive.")

    def test_someone_else(self):
        """A username or an email address of another user is refused, and that user is unchanged."""
        row = self.row()
        self.assertEqual(self.statuses(row), ["created"])
        same_username = {**row, "email": f"{self.prefix}_x@example.com"}
        same_email = {**row, "username": f"{self.prefix}_x"}
        self.assert_refused(same_username, "This username belongs to a user with another email address.")
        self.assert_refused(same_email, "belongs to a user with another username")
        self.client.force_login(self.admin_user)
        self.assert_refused(same_email, f"belongs to the user {row['username']}")
        self.assertEqual(User.objects.get(username=row["username"]).email, row["email"])

    def test_invalid_rows(self):
        """A row with a missing or invalid value is refused, with the reason."""
        self.assert_refused(self.row(lastName=" "), "Enter an email address, a first name and a last name.")
        self.assert_refused(self.row(username=" "), "Enter a username.")
        self.assert_refused(self.row(email="nobody"), "The email address isn't valid.")
        self.assert_refused(self.row(username=f"{self.prefix} with spaces"), "Enter a valid username")
        self.assert_refused(self.row(password="12345"), "This password is too")

    def test_invalid_requests(self):
        """A body that isn't a valid request is refused, and the response doesn't repeat its values."""
        too_many = [self.row() for _ in range(MAX_NEW_USERS + 1)]
        bodies: list[SmarterDictType] = [{"users": []}, {"users": too_many}, {"language": "xx"}, {"extra": PASSWORD}]
        for overrides in bodies:
            with self.subTest(overrides=list(overrides)):
                response = self.post(self.row(), status=HTTPStatus.BAD_REQUEST, dry_run=False, **overrides)
                self.assertEqual(response["detail"], "Invalid request.")
        malformed = self.client.post(self.url, data="{", content_type="application/json")
        self.assertEqual(malformed.status_code, HTTPStatus.BAD_REQUEST)

    def test_failures_are_not_explained(self):
        """A failure of the command returns a fixed message, and the user's details are in neither it nor the log."""
        for error in (CommandError("secret detail"), RuntimeError("secret detail")):
            with (
                self.subTest(error=type(error).__name__),
                patch.object(new_users, "run_create_user", side_effect=error),
                patch.object(new_users, "logger") as logger,
            ):
                result = self.post(self.row())["results"][0]
                self.assertEqual(result, {"status": "refused", "message": "The user could not be created."})
                logged = str(logger.mock_calls)
                self.assertNotIn("secret detail", logged)
                self.assertNotIn(self.prefix, logged)
