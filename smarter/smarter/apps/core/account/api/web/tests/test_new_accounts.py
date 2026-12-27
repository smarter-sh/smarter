"""
Test the Add New Account page's API, :mod:`smarter.apps.core.account.api.web.new_accounts`.

No email is sent, because the account contact's welcome email is patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.conf import settings
from django.core.management import CommandError
from django.test import Client
from django.urls import reverse
from django.utils.crypto import get_random_string

from smarter.apps.core.account.api.web import new_accounts
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.const import MAX_NEW_ACCOUNTS
from smarter.apps.core.account.hierarchy.sharing import readable_account_ids
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.session.profile_selection import (
    SELECTED_USER_PROFILE_SESSION_KEY,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.account.urls import AccountReverseNames
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.tests.resource_views import assert_console_page


class TestNewAccounts(TestAccountMixin):
    """
    Test that staff and superusers create accounts in bulk, and which rows are refused.

    Each row of the page is an account, and the page first checks the rows and then creates them, so
    :meth:`assert_refused` checks that both requests refuse a row. Staff join the accounts that they create and must
    place them under an account that they administer; only a superuser creates a top-level account. An existing account
    is never changed. The staff user is signed in, and the accounts that a test creates are deleted after it.
    """

    staff_user: User
    staff_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with patch.object(AccountContact, "send_welcome_email"):
            username = f"test_staff_{cls.hash_suffix}"
            cls.staff_user = User.objects.create_user(username, email=f"{username}@example.com", is_staff=True)
            cls.staff_profile = UserProfile.objects.create(
                user=cls.staff_user, account=cls.account, language="es", is_test=True
            )

    @classmethod
    def tearDownClass(cls):
        AccountContact.objects.filter(email=cls.staff_user.email).delete()
        cls.staff_user.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.staff_user)
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.new_accounts}")
        self.prefix = f"TestNew {get_random_string(8)}"
        welcome = patch.object(AccountContact, "send_welcome_email")
        self.send_welcome_email = welcome.start()
        self.addCleanup(welcome.stop)
        self.addCleanup(self.delete_new_accounts)

    def delete_new_accounts(self):
        """Delete the accounts that a test created, with their profiles and contacts."""
        # newest first, because an account that has others under it can't be deleted.
        for account in Account.objects.filter(company_name__startswith=self.prefix).order_by("-pk"):
            UserProfile.objects.filter(account=account).delete()
            AccountContact.objects.filter(account=account).delete()
            account.delete()

    def row(self, suffix: str = "Physics", account_number: str = "", **overrides) -> SmarterDictType:
        """Return an account's row, as the page sends it."""
        row: SmarterDictType = {
            "companyName": f"{self.prefix} {suffix}",
            "accountNumber": account_number,
            "parent": str(self.account.account_number),
            "shareScope": "",
            "useSharedResources": True,
            "isActive": True,
            "country": "CA",
            "language": "fr-CA",
            "timezone": "America/Vancouver",
            "currency": "CAD",
            "phoneNumber": "",
            "address1": "",
            "address2": "",
            "city": "",
            "state": "",
            "postalCode": "",
        }
        row.update(overrides)
        return row

    def create(self, suffix: str, **overrides) -> Account:
        """Create an account as the session's user, and return it."""
        result = self.post(self.row(suffix, **overrides))["results"][0]
        self.assertEqual(result["status"], "created", result["message"])
        return Account.objects.get(account_number=result["accountNumber"])

    def post(self, *rows, dry_run: bool = False, status: int = HTTPStatus.OK, **overrides) -> SmarterDictType:
        """Post rows, and return the response's JSON."""
        body = {"dryRun": dry_run, "accounts": list(rows), **overrides}
        response = self.client.post(self.url, data=json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def new_accounts(self):
        """Return the accounts that the test created."""
        return Account.objects.filter(company_name__startswith=self.prefix)

    def assert_refused(self, row: SmarterDictType, message: str):
        """A row is refused with a message, by the check and by the creation, and nothing is created."""
        count = Account.objects.count()
        for dry_run in (True, False):
            result = self.post(row, dry_run=dry_run)["results"][0]
            self.assertEqual(result["status"], "refused")
            self.assertIn(message, result["message"])
        self.assertEqual(Account.objects.count(), count)

    def test_page(self):
        """The page is the console's."""
        url = reverse(f"{AccountReverseNames.namespace}:{AccountReverseNames.add_accounts}")
        self.assertEqual(url, "/account/add/")
        assert_console_page(self, url)

    def test_only_staff(self):
        self.assertEqual(self.url, "/api/web/account/new-accounts/")
        self.client.force_login(self.non_admin_user)
        self.post(self.row(), status=HTTPStatus.FORBIDDEN)
        self.assertFalse(self.new_accounts().exists())

    def test_staff_create_and_join(self):
        """A staff user joins the accounts that they create, isn't welcomed, and stays on their own profile."""
        rows = [self.row(), self.row("Chemistry", " 9999-0000-0005 ")]
        self.addCleanup(Account.objects.filter(account_number="9999-0000-0005").delete)
        checked = self.post(*rows, dry_run=True)["results"]
        self.assertEqual([result["status"] for result in checked], ["new", "new"])
        self.assertFalse(self.new_accounts().exists())

        results = self.post(*rows)["results"]
        self.assertEqual([result["status"] for result in results], ["created", "created"])
        self.assertEqual(results[1]["accountNumber"], "9999-0000-0005")
        for row, result in zip(rows, results):
            account = Account.objects.get(account_number=result["accountNumber"])
            self.assertEqual(account.company_name, row["companyName"])
            profile = UserProfile.objects.get(user=self.staff_user, account=account)
            self.assertTrue(profile.is_account_admin)
            self.assertEqual(profile.language, "es")
            contact = AccountContact.objects.get(account=account)
            self.assertEqual(contact.email, self.staff_user.email)
            self.assertTrue(contact.is_primary)
        self.send_welcome_email.assert_not_called()
        self.assertEqual(self.client.session[SELECTED_USER_PROFILE_SESSION_KEY], self.staff_profile.pk)

        # the Add New User page now offers them.
        url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.new_users}")
        number = results[0]["accountNumber"]
        options = json.loads(self.client.get(url, {"account": number}).content)
        self.assertEqual(options["account"]["accountNumber"], number)

        # a second request keeps the profile that the session has.
        self.post(self.row("Biology"))
        self.assertEqual(self.client.session[SELECTED_USER_PROFILE_SESSION_KEY], self.staff_profile.pk)

    def test_superuser_does_not_join(self):
        self.client.force_login(self.admin_user)
        self.assertEqual(self.post(self.row())["results"][0]["status"], "created")
        self.assertFalse(UserProfile.objects.filter(account=self.new_accounts().get()).exists())

    def test_refusals(self):
        """An account that exists is never changed, and an invalid one isn't created."""
        taken = str(self.account.account_number)
        self.assert_refused(self.row(account_number=taken), "Another account has this account number.")
        self.assert_refused(
            self.row(companyName=str(self.account.company_name).upper()),
            "Another account has this company name.",
        )
        self.assert_refused(self.row(companyName=" "), "Enter a company name.")
        self.assert_refused(self.row("x" * 256), "The company name is too long.")
        self.assert_refused(self.row(account_number="1234"), "Enter the account number as")
        self.assert_refused(self.row(account_number="9999-9999-9999"), "This account number is reserved.")

    def test_details(self):
        """Every field is saved, an empty one as the model's default."""
        account = self.create(
            "Full",
            isActive=False,
            useSharedResources=False,
            phoneNumber=" 604-555-0100 ",
            address1="1 Main Mall",
            address2="Room 2",
            city="Vancouver",
            state="BC",
            postalCode="V6T 1Z4",
        )
        self.assertFalse(account.is_active)
        self.assertFalse(account.use_shared_resources)
        self.assertEqual(account.phone_number, "604-555-0100")
        self.assertEqual((account.address1, account.address2), ("1 Main Mall", "Room 2"))
        self.assertEqual((account.city, account.state, account.postal_code), ("Vancouver", "BC", "V6T 1Z4"))
        self.assertEqual((account.country, account.language), ("CA", "fr-CA"))
        self.assertEqual((account.timezone, account.currency), ("America/Vancouver", "CAD"))

        bare = self.create("Bare", country="", language="", timezone="", currency="")
        self.assertTrue(bare.is_active)
        self.assertTrue(bare.use_shared_resources)
        self.assertEqual((bare.country, bare.currency, bare.timezone), ("USA", "USD", None))
        self.assertEqual(bare.parent, self.account)
        self.assertIsNone(bare.share_scope)

    def test_invalid_details(self):
        self.assert_refused(self.row(country="Canada"), "The country isn't an ISO 3166 code")
        self.assert_refused(self.row(language="xx-YY"), "The language isn't a language tag")
        self.assert_refused(self.row(timezone="Vancouver"), "The time zone isn't an IANA time zone")
        self.assert_refused(self.row(currency="dollars"), "The currency isn't an ISO 4217 code")
        self.assert_refused(self.row(postalCode="1" * 21), "This value is too long: postal code.")

    def test_organization(self):
        """A staff user creates a company and its departments, each sharing with the account that its row names."""
        company = self.create("Company", shareScope="self")
        self.assertEqual(company.share_scope, company)
        number = str(company.account_number)
        it_department = self.create("IT", parent=number, shareScope=number)
        self.assertEqual(it_department.parent, company)
        self.assertEqual(it_department.share_scope, company)
        team = self.create("Team", parent=str(it_department.account_number), shareScope=number)
        self.assertIn(it_department.pk, readable_account_ids(team.pk))
        self.assertIn(team.pk, readable_account_ids(it_department.pk))
        private = self.create("HR", parent=number)
        self.assertNotIn(private.pk, readable_account_ids(team.pk))

    def test_only_a_superuser_creates_a_top_level_account(self):
        """Staff must choose a parent, as a top-level account's owner is billed, and can't name the Smarter account."""
        for parent in ("", " ", SMARTER_ACCOUNT_NUMBER):
            with self.subTest(parent=parent):
                self.assert_refused(self.row(parent=parent), "Only a superuser can create a top-level account")
        self.client.force_login(self.admin_user)
        self.assertIsNone(self.create("Company", parent="").parent)
        # the same place in the tree: an account without a parent is directly under the Smarter account.
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.assertEqual(self.create("Other company", parent=SMARTER_ACCOUNT_NUMBER).parent, root)

    def test_hierarchy_permissions(self):
        """A staff user can't put an account under one they don't administer, nor share with the whole platform."""
        self.client.force_login(self.admin_user)
        other = self.create("Other")
        number = str(other.account_number)
        self.client.force_login(self.staff_user)
        unknown = "doesn't exist, or you don't administer it."
        self.assert_refused(self.row(parent=number), unknown)
        self.assert_refused(self.row(parent="0000-0000-0000"), unknown)
        self.assert_refused(self.row(shareScope=number), "An account can share only with")
        own = str(self.account.account_number)
        self.assert_refused(self.row(parent=own, shareScope=number), "An account can share only with")
        self.assert_refused(self.row(shareScope=SMARTER_ACCOUNT_NUMBER), "Only a superuser can share")

        self.client.force_login(self.admin_user)
        shared = self.create("Shared", parent=number, shareScope=SMARTER_ACCOUNT_NUMBER)
        self.assertEqual(shared.parent, other)
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.assertEqual(shared.share_scope, root)

    def test_options(self):
        """The options are the platform's regional settings, without a list of accounts."""
        options = json.loads(self.client.get(self.url).content)
        self.assertNotIn("parents", options)
        self.assertIsNone(options["everyone"])
        self.assertEqual(options["defaults"], {"country": "US", "language": "en", "timezone": "UTC", "currency": "USD"})
        self.assertIn(options["defaults"]["timezone"], options["timezones"])
        self.assertIn(options["defaults"]["country"], options["countries"])
        # the languages that the page offers are valid for an account.
        for code, _name in settings.LANGUAGES:
            with self.subTest(code=code):
                self.assertEqual(self.post(self.row(language=code), dry_run=True)["results"][0]["status"], "new")
        self.assertIn("CA", options["countries"])
        self.assertIn("America/Vancouver", options["timezones"])
        self.assertNotIn("EST5EDT", options["timezones"])
        self.assertIn("CAD", options["currencies"])
        self.client.force_login(self.admin_user)
        options = json.loads(self.client.get(self.url).content)
        self.assertEqual(options["everyone"]["accountNumber"], SMARTER_ACCOUNT_NUMBER)
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FORBIDDEN)

    def test_one_refusal_does_not_stop_the_others(self):
        results = self.post(self.row(), self.row(), self.row("Chemistry"))["results"]
        self.assertEqual([result["status"] for result in results], ["created", "refused", "created"])

    def test_invalid_requests(self):
        too_many = [self.row()] * (MAX_NEW_ACCOUNTS + 1)
        bodies: list[SmarterDictType] = [{"accounts": []}, {"accounts": too_many}, {"extra": 1}]
        for overrides in bodies:
            with self.subTest(overrides=list(overrides)):
                self.post(self.row(), status=HTTPStatus.BAD_REQUEST, dry_run=False, **overrides)

    def test_a_failure_creates_nothing(self):
        """A failure of the command, or of joining the account, gives a fixed message, and leaves no account."""
        for name, error in (
            ("run_create_account", CommandError("detail")),
            ("join_as_administrator", RuntimeError("detail")),
        ):
            with self.subTest(name=name), patch.object(new_accounts, name, side_effect=error):
                result = self.post(self.row())["results"][0]
                self.assertEqual(result["status"], "refused")
                self.assertEqual(result["message"], "The account could not be created.")
                self.assertFalse(self.new_accounts().exists())
