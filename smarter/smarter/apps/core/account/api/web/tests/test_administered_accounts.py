"""
Test the accounts that the Add New User and Add New Account pages suggest.

They come from :mod:`smarter.apps.core.account.api.web.administered_accounts`.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web import administered_accounts
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class TestAdministeredAccounts(TestAccountMixin):
    """
    Test that the suggested accounts never reveal an account that the user doesn't know.

    Staff are offered the accounts that they belong to, and a superuser every account. The class creates a company, a
    department under it, an IT team under the department, and a separate company, the stranger. ``staff_user`` belongs
    to the company and to the team, but not to the department between them, so a suggestion that names the department is
    an error. Welcome emails are patched.
    """

    company: Account
    department: Account
    team: Account
    stranger: Account
    staff_user: User
    prefix: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prefix = f"TestSuggest_{cls.hash_suffix}"
        cls.company = Account.objects.create(company_name=f"{cls.prefix} Company")
        cls.department = Account.objects.create(company_name=f"{cls.prefix} Department", parent=cls.company)
        cls.team = Account.objects.create(company_name=f"{cls.prefix} Team", parent=cls.department)
        cls.stranger = Account.objects.create(company_name=f"{cls.prefix} Stranger")
        username = f"test_suggest_{cls.hash_suffix}"
        with patch.object(AccountContact, "send_welcome_email"):
            cls.staff_user = User.objects.create_user(username, email=f"{username}@example.com", is_staff=True)
            for account in (cls.company, cls.team):
                UserProfile.objects.create(user=cls.staff_user, account=account, is_test=True)

    @classmethod
    def tearDownClass(cls):
        AccountContact.objects.filter(email=cls.staff_user.email).delete()
        cls.staff_user.delete()
        # an account's parent is protected, so the lowest goes first.
        for account in (cls.team, cls.department, cls.company, cls.stranger):
            account.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.staff_user)
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.administered_accounts}")

    def suggest(self, text: str = "", **query) -> list[SmarterDictType]:
        """Return the accounts that are suggested for some text."""
        response = self.client.get(self.url, {"q": text, **query})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:300])
        return json.loads(response.content)["accounts"]

    def names(self, text: str = "", **query) -> list[str]:
        """Return the names of the accounts that are suggested for some text."""
        return [account["name"] for account in self.suggest(text, **query)]

    def test_staff_see_only_their_own_accounts(self):
        """No text that staff type returns an account that they don't belong to."""
        self.assertEqual(self.url, "/api/web/account/administered-accounts/")
        own = [self.company.company_name, self.team.company_name]
        self.assertEqual(self.names(), own)
        self.assertEqual(self.names(f" {self.prefix.upper()} "), own)
        self.assertEqual(self.names(str(self.team.account_number)), [self.team.company_name])
        self.assertEqual(self.names("Stranger"), [])
        self.assertEqual(self.names(str(self.stranger.account_number)), [])

    def test_staff_see_only_their_own_ancestors(self):
        """The department above the team isn't named, because the user doesn't belong to it."""
        suggestions = {account["name"]: account["ancestors"] for account in self.suggest(self.prefix)}
        company = {"accountNumber": self.company.account_number, "name": self.company.company_name}
        self.assertEqual(suggestions, {self.company.company_name: [], self.team.company_name: [company]})

    def test_the_account_page_finds_those_below_too(self):
        """``toOpen`` adds the department, which is under the user's company.

        The stranger is still unknown.
        """
        below = [account.company_name for account in (self.company, self.department, self.team)]
        self.assertEqual(self.names(self.prefix, toOpen="true"), below)
        self.assertEqual(self.names("Stranger", toOpen="true"), [])

    def test_a_superuser_sees_every_account(self):
        self.client.force_login(self.admin_user)
        self.assertEqual(len(self.names(self.prefix)), 4)
        team = self.suggest(self.team.company_name)[0]
        ancestors = [ancestor["name"] for ancestor in team["ancestors"]]
        self.assertEqual(ancestors, [self.department.company_name, self.company.company_name])
        self.assertEqual(len(self.suggest(SMARTER_ACCOUNT_NUMBER)), 1)
        self.assertEqual(self.suggest(SMARTER_ACCOUNT_NUMBER, asParent="true"), [])

    def test_the_most_suggestions(self):
        """No more than ``MAX_ACCOUNT_CHOICES`` accounts are suggested."""
        self.client.force_login(self.admin_user)
        with patch.object(administered_accounts, "MAX_ACCOUNT_CHOICES", 2):
            self.assertEqual(len(self.suggest(self.prefix)), 2)

    def test_only_staff(self):
        """Any other signed-in user is refused, and a visitor is sent to sign in."""
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FORBIDDEN)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FOUND)
