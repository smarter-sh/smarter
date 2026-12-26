"""
Test the diagram of what an account's sharing results in, ``smarter.apps.core.account.api.web.sharing_map``.

It also tests the account tree that the diagram is computed from, :mod:`smarter.apps.core.account.hierarchy.tree`. No
email is sent, because the account contact's welcome email is patched.
"""

import dataclasses
from http import HTTPStatus
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web import sharing_map
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.hierarchy.sharing import readable_account_ids
from smarter.apps.core.account.hierarchy.tree import AccountNode, AccountTree
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class TestSharingMap(TestAccountMixin):
    """
    Test which accounts the diagram of an account's sharing shows, for saved and for unsaved settings.

    The diagram must agree with the rule that decides who may read what, name no account that the user may not open, and
    refuse settings that the user couldn't save. The class creates a company with two departments, an IT department that
    shares with the whole company and an HR department with a team under it, and a separate company, the stranger. The
    staff users are ``company_user``, who may open every account of the company, and ``team_user``, who may open only
    the team; ``superuser`` is a superuser. Welcome emails are patched.
    """

    company: Account
    it: Account
    hr: Account
    team: Account
    stranger: Account
    root: Account
    company_user: User
    team_user: User
    superuser: User
    prefix: str
    url: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prefix = f"TestMap_{cls.hash_suffix}"
        cls.root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        cls.company = Account.objects.create(company_name=f"{cls.prefix} Company")
        cls.it = Account.objects.create(company_name=f"{cls.prefix} IT", parent=cls.company, share_scope=cls.company)
        cls.hr = Account.objects.create(company_name=f"{cls.prefix} HR", parent=cls.company)
        cls.team = Account.objects.create(company_name=f"{cls.prefix} Team", parent=cls.hr)
        cls.stranger = Account.objects.create(company_name=f"{cls.prefix} Stranger")
        cls.company_user = cls.create_user("company", cls.company)
        cls.team_user = cls.create_user("team", cls.team)
        cls.superuser = cls.create_user("super", cls.stranger, is_superuser=True)
        cls.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.sharing_map}")

    @classmethod
    def tearDownClass(cls):
        for user in (cls.company_user, cls.team_user, cls.superuser):
            AccountContact.objects.filter(email=user.email).delete()
            user.delete()
        accounts = Account.objects.filter(company_name__startswith=cls.prefix)
        accounts.update(parent=None, share_scope=None)
        for account in accounts:
            account.delete()
        super().tearDownClass()

    @classmethod
    def create_user(cls, name: str, account: Account, is_superuser: bool = False) -> User:
        """Create a staff user who belongs to an account."""
        username = f"test_map_{name}_{cls.hash_suffix}"
        with patch.object(AccountContact, "send_welcome_email"):
            user = User.objects.create_user(
                username, email=f"{username}@example.com", is_staff=True, is_superuser=is_superuser
            )
            UserProfile.objects.create(user=user, account=account, is_test=True)
        return user

    def get(
        self, user: User, account: Account | None = None, status: int = HTTPStatus.OK, **params: str
    ) -> SmarterDictType:
        """Get the diagram of an account, or of a new one, with the form's settings, and return the response's JSON."""
        client = Client()
        client.force_login(user)
        if account is not None:
            params["account"] = str(account.account_number)
        response = client.get(self.url, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def names(self, group: SmarterDictType) -> list[str]:
        """Return the names in a group without the prefix, except accounts of other tests and of the platform."""
        own = [account["name"] for account in group["accounts"] if account["name"].startswith(self.prefix)]
        return [name.removeprefix(f"{self.prefix} ") for name in own]

    def turn_off(self, account: Account):
        """Turn an account's use of shared resources off, until the test ends."""
        account.use_shared_resources = False
        account.save()

        def restore():
            account.use_shared_resources = True
            account.save()

        self.addCleanup(restore)

    def assert_tree_follows_the_rule(self):
        """Assert, for every pair of accounts, that the tree in memory agrees with the rule of who may read what."""
        tree = AccountTree.from_database()
        for reader_id in tree.nodes:
            expected = set(readable_account_ids(reader_id))
            usable = {owner_id for owner_id in tree.nodes if tree.may_use(reader_id, owner_id)}
            self.assertEqual(usable, expected, f"account {reader_id}")

    def test_tree_follows_the_rule(self):
        """They agree with sharing on, and with it off for an account, for one under it, and for both."""
        self.assert_tree_follows_the_rule()
        self.turn_off(self.hr)
        self.assert_tree_follows_the_rule()
        self.turn_off(self.team)
        self.assert_tree_follows_the_rule()
        # one above both, whose own department shares with them.
        self.turn_off(self.company)
        self.assert_tree_follows_the_rule()

    def test_tree_survives_a_cycle(self):
        """A cycle, which only a direct database edit could create, doesn't stop the tree from being built."""
        first = AccountNode(pk=1, parent_id=2, share_scope_id=None, uses_shared=True)
        second = dataclasses.replace(first, pk=2, parent_id=1)
        tree = AccountTree([first, second])
        self.assertEqual(tree.ancestors(1), [1, 2])
        self.assertIsNone(tree.boundary(1))

    def test_department_that_shares(self):
        """IT shares with its company, which shares nothing with it."""
        self.assertEqual(self.url, "/api/web/account/sharing-map/")
        result = self.get(self.company_user, self.it)
        self.assertEqual(self.names(result["usedBy"]["shared"]), ["Company", "HR", "Team"])
        self.assertEqual(self.names(result["usedBy"]["refused"]), [])
        self.assertEqual(self.names(result["usedBy"]["unshared"]), [])
        self.assertFalse(result["usedBy"]["shared"]["hasHidden"])
        smarter = result["uses"]["shared"]["accounts"][0]
        self.assertEqual(smarter["accountNumber"], SMARTER_ACCOUNT_NUMBER)
        self.assertTrue(smarter["isPlatform"])
        self.assertEqual(self.names(result["uses"]["unshared"]), ["Company", "HR", "Team"])
        company = result["uses"]["unshared"]["accounts"][0]
        self.assertTrue(company["isAbove"])
        team = result["uses"]["unshared"]["accounts"][2]
        self.assertFalse(team["isAbove"])
        # another organization is in none of the groups.
        self.assertNotIn(str(self.stranger.company_name), json.dumps(result))

    def test_switch_that_is_not_saved(self):
        """Turning HR's switch off refuses IT's resources, in the diagram alone."""
        result = self.get(self.company_user, self.hr)
        self.assertEqual(self.names(result["uses"]["shared"]), ["IT"])
        result = self.get(self.company_user, self.hr, useSharedResources="false")
        self.assertEqual(self.names(result["uses"]["shared"]), [])
        self.assertEqual(self.names(result["uses"]["refused"]), ["IT"])
        self.assertEqual(result["uses"]["refused"]["accounts"][0]["refusedBy"], self.hr.company_name)
        self.assertTrue(result["uses"]["shared"]["accounts"][0]["isPlatform"])
        self.hr.refresh_from_db()
        self.assertTrue(self.hr.use_shared_resources)

    def test_accounts_that_refuse(self):
        """IT's diagram shows that HR refuses its resources, and so does the team under HR."""
        self.turn_off(self.hr)
        result = self.get(self.company_user, self.it)
        self.assertEqual(self.names(result["usedBy"]["shared"]), ["Company"])
        self.assertEqual(self.names(result["usedBy"]["refused"]), ["HR", "Team"])
        for account in result["usedBy"]["refused"]["accounts"]:
            self.assertEqual(account["refusedBy"], self.hr.company_name)

    def test_sharing_that_is_not_saved(self):
        """A superuser tries each choice of who to share with, and another parent."""
        result = self.get(self.superuser, self.hr, shareScope="")
        self.assertEqual(self.names(result["usedBy"]["shared"]), [])
        self.assertEqual(self.names(result["usedBy"]["unshared"]), ["Company", "IT", "Team"])
        result = self.get(self.superuser, self.hr, shareScope="self")
        self.assertEqual(self.names(result["usedBy"]["shared"]), ["Team"])
        result = self.get(self.superuser, self.hr, shareScope=str(self.company.account_number))
        self.assertEqual(self.names(result["usedBy"]["shared"]), ["Company", "IT", "Team"])
        # under another company, it and its team leave IT's reach.
        result = self.get(self.superuser, self.hr, parent=str(self.stranger.account_number))
        self.assertEqual(self.names(result["uses"]["shared"]), [])
        self.assertEqual(self.names(result["usedBy"]["unshared"]), ["Stranger", "Team"])
        self.hr.refresh_from_db()
        self.assertEqual(self.hr.parent, self.company)
        self.assertIsNone(self.hr.share_scope)

    def test_whole_platform(self):
        """The Smarter account shares with every account, of which the diagram names the first few."""
        result = self.get(self.superuser, self.root)
        shared = result["usedBy"]["shared"]
        everyone_else = Account.objects.exclude(pk=self.root.pk).count()
        self.assertEqual(len(shared["accounts"]), sharing_map.MAX_SHARING_ACCOUNTS)
        self.assertEqual(shared["more"], everyone_else - sharing_map.MAX_SHARING_ACCOUNTS)
        self.assertEqual(result["uses"]["unshared"], {"accounts": [], "more": 0, "hasHidden": False})

    def test_does_not_name_what_the_user_may_not_open(self):
        """The team's staff see that something is shared with them, but not by which account."""
        result = self.get(self.team_user, self.team)
        shared = result["uses"]["shared"]
        self.assertEqual([account["accountNumber"] for account in shared["accounts"]], [SMARTER_ACCOUNT_NUMBER])
        self.assertTrue(shared["hasHidden"])
        self.assertEqual(result["usedBy"]["unshared"], {"accounts": [], "more": 0, "hasHidden": False})
        self.turn_off(self.hr)
        refused = self.get(self.team_user, self.team)["uses"]["refused"]
        self.assertEqual(refused, {"accounts": [], "more": 0, "hasHidden": True})

    def test_new_account(self):
        """An account that doesn't exist yet has a diagram, which names only other accounts."""
        company_number = str(self.company.account_number)
        result = self.get(self.company_user, parent=company_number, shareScope=company_number)
        self.assertEqual(self.names(result["uses"]["shared"]), ["IT"])
        self.assertEqual(self.names(result["usedBy"]["shared"]), ["Company", "HR", "IT", "Team"])
        result = self.get(self.company_user, parent=company_number, shareScope="self", useSharedResources="false")
        self.assertEqual(self.names(result["uses"]["refused"]), ["IT"])
        self.assertEqual(result["uses"]["refused"]["accounts"][0]["refusedBy"], "")
        self.assertEqual(self.names(result["usedBy"]["shared"]), [])
        # a top-level account, which only a superuser may create.
        result = self.get(self.superuser)
        self.assertTrue(result["uses"]["shared"]["accounts"][0]["isPlatform"])
        self.assertEqual(self.names(result["usedBy"]["unshared"]), [])
        errors = self.get(self.company_user, status=HTTPStatus.BAD_REQUEST)
        self.assertIn("Choose a parent account", errors["detail"])

    def test_refuses_what_the_user_could_not_save(self):
        """Settings that the user couldn't save are refused, so that they can't learn the effect of such a change."""
        bad_request = HTTPStatus.BAD_REQUEST
        errors = self.get(self.company_user, self.hr, status=bad_request, shareScope="self")
        self.assertIn("You can't change some of these values.", errors["detail"])
        errors = self.get(self.superuser, self.hr, status=bad_request, parent=str(self.team.account_number))
        self.assertIn("An account can't be under itself", errors["detail"])
        stranger_number = str(self.stranger.account_number)
        errors = self.get(self.superuser, self.hr, status=bad_request, shareScope=stranger_number)
        self.assertIn("An account can share only with", errors["detail"])
        self.get(self.company_user, self.stranger, status=HTTPStatus.NOT_FOUND)

    def test_only_staff(self):
        """Any other user gets a 403."""
        user = self.create_user("plain", self.company)
        self.addCleanup(user.delete)
        self.addCleanup(AccountContact.objects.filter(email=user.email).delete)
        user.is_staff = False
        user.save()
        self.get(user, self.company, status=HTTPStatus.FORBIDDEN)
