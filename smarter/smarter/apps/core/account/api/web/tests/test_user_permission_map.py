"""
Test the diagram of what a user's permissions result in, ``smarter.apps.core.account.api.web.user_permission_map``.

No email is sent, because the account contact's welcome email is patched.
"""

from http import HTTPStatus
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web import user_permission_map
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class TestUserPermissionMap(TestAccountMixin):
    """
    Test what the diagram shows of a user's permissions, for saved and for unsaved settings.

    The diagram names no account that the signed-in user may not see, and refuses settings that they couldn't save. The
    class creates a company, an IT department that shares with all of it, a team under the company, and a separate
    company, the stranger. Four users belong to them:

    - ``staff``: a staff user of the company and of IT;
    - ``ada``: an ordinary user of both, whom ``staff`` may change;
    - ``bob``: an ordinary user of the company and of the stranger's account, whom ``staff`` may only see;
    - ``superuser``: a superuser, who belongs to the stranger's account.

    Welcome emails are patched.
    """

    company: Account
    it: Account
    team: Account
    stranger: Account
    staff: User
    ada: User
    bob: User
    superuser: User
    prefix: str
    url: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prefix = f"TestPermMap_{cls.hash_suffix}"
        cls.company = Account.objects.create(company_name=f"{cls.prefix} Company")
        cls.it = Account.objects.create(company_name=f"{cls.prefix} IT", parent=cls.company, share_scope=cls.company)
        cls.team = Account.objects.create(company_name=f"{cls.prefix} Team", parent=cls.company)
        cls.stranger = Account.objects.create(company_name=f"{cls.prefix} Stranger")
        cls.staff = cls.create_user("staff", [cls.company, cls.it], is_staff=True)
        cls.ada = cls.create_user("ada", [cls.company, cls.it])
        cls.bob = cls.create_user("bob", [cls.company, cls.stranger])
        cls.superuser = cls.create_user("super", [cls.stranger], is_staff=True, is_superuser=True)
        cls.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.user_permission_map}")

    @classmethod
    def tearDownClass(cls):
        for user in (cls.staff, cls.ada, cls.bob, cls.superuser):
            AccountContact.objects.filter(email=user.email).delete()
            user.delete()
        accounts = Account.objects.filter(company_name__startswith=cls.prefix)
        accounts.update(parent=None, share_scope=None)
        for account in accounts:
            account.delete()
        super().tearDownClass()

    @classmethod
    def create_user(
        cls, name: str, accounts: list[Account], is_staff: bool = False, is_superuser: bool = False
    ) -> User:
        """Create a user who belongs to some accounts."""
        username = f"test_permmap_{name}_{cls.hash_suffix}"
        with patch.object(AccountContact, "send_welcome_email"):
            user = User.objects.create_user(
                username, email=f"{username}@example.com", is_staff=is_staff, is_superuser=is_superuser
            )
            for account in accounts:
                UserProfile.objects.create(user=user, account=account, is_test=True)
        return user

    def get(
        self, acting_user: User, user: User, account: Account | None = None, status: int = HTTPStatus.OK, **params: str
    ) -> SmarterDictType:
        """Get the diagram of a user, with the form's settings, and return the response's JSON."""
        client = Client()
        client.force_login(acting_user)
        params["user"] = str(user.pk)
        if account is not None:
            params["account"] = str(account.account_number)
        response = client.get(self.url, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        return json.loads(response.content)

    def names(self, scope: SmarterDictType) -> list[str]:
        """Return the names of a scope's accounts without the prefix, with the Smarter account named ``Smarter``."""
        retval = []
        for account in scope["accounts"]:
            if account["accountNumber"] == SMARTER_ACCOUNT_NUMBER:
                retval.append("Smarter")
            else:
                retval.append(account["name"].removeprefix(f"{self.prefix} "))
        return retval

    def permissions(self, result: SmarterDictType) -> dict[str, SmarterDictType]:
        """Return the response's permissions, by kind."""
        return {permission["kind"]: permission for permission in result["permissions"]}

    def states(self, result: SmarterDictType) -> dict[str, str]:
        """Return each permission's state and reason, by kind."""
        retval = {}
        for permission in result["permissions"]:
            retval[permission["kind"]] = f"{permission['state']}: {permission['reason']}"
        return retval

    def test_ordinary_user(self):
        """Ada uses her own resources and those that are shared with her accounts, and nothing more."""
        self.assertEqual(self.url, "/api/web/account/user-permission-map/")
        result = self.get(self.staff, self.ada, self.company)
        accounts = [
            (account["name"].removeprefix(f"{self.prefix} "), account["isShown"]) for account in result["accounts"]
        ]
        self.assertEqual(accounts, [("Company", True), ("IT", False)])
        self.assertEqual({account["administers"] for account in result["accounts"]}, {"no"})
        self.assertTrue(result["accounts"][0]["isTest"])
        self.assertEqual(result["hiddenAccounts"], 0)
        self.assertEqual(
            self.states(result),
            {
                "own_resources": "granted: member",
                "shared_resources": "granted: member",
                "manage_resources": "denied: needs_admin",
                "manage_users": "denied: needs_staff",
                "manage_accounts": "denied: needs_staff",
                "django_admin": "denied: needs_staff",
                "everything": "denied: needs_superuser",
            },
        )
        permissions = self.permissions(result)
        self.assertEqual(self.names(permissions["own_resources"]["scope"]), ["Company", "IT"])
        # the Smarter account shares with every account. IT is her own, so it isn't shared with her.
        self.assertEqual(self.names(permissions["shared_resources"]["scope"])[0], "Smarter")
        self.assertNotIn("IT", self.names(permissions["shared_resources"]["scope"]))

    def test_account_admin_that_is_not_saved(self):
        """As the company's account admin, Ada would manage its resources, but not IT's; nothing is saved."""
        result = self.get(self.staff, self.ada, self.company, isAccountAdmin="true")
        administers = [account["administers"] for account in result["accounts"]]
        self.assertEqual(administers, ["account_admin", "no"])
        manage = self.permissions(result)["manage_resources"]
        self.assertEqual((manage["state"], manage["reason"]), ("granted", "account_admin"))
        self.assertEqual(self.names(manage["scope"]), ["Company"])
        self.assertEqual(self.permissions(result)["manage_users"]["state"], "denied")
        profile = UserProfile.objects.get(user=self.ada, account=self.company)
        self.assertFalse(profile.is_account_admin)

    def test_staff_that_is_not_saved(self):
        """As staff, Ada would administer both accounts, their users, the team under the company, and Django's admin."""
        result = self.get(self.staff, self.ada, self.it, role="staff")
        self.assertEqual({account["administers"] for account in result["accounts"]}, {"staff"})
        states = self.states(result)
        self.assertEqual(states["manage_resources"], "granted: staff")
        self.assertEqual(states["manage_users"], "granted: staff")
        self.assertEqual(states["manage_accounts"], "granted: staff")
        self.assertEqual(states["django_admin"], "granted: staff")
        self.assertEqual(states["everything"], "denied: needs_superuser")
        permissions = self.permissions(result)
        self.assertEqual(self.names(permissions["manage_users"]["scope"]), ["Company", "IT"])
        self.assertEqual(self.names(permissions["manage_accounts"]["scope"]), ["IT", "Team"])
        self.assertTrue(result["accounts"][1]["isShown"])
        self.ada.refresh_from_db()
        self.assertFalse(self.ada.is_staff)

    def test_superuser(self):
        """A superuser may do everything, everywhere."""
        result = self.get(self.superuser, self.ada, role="superuser")
        states = self.states(result)
        for kind in ("shared_resources", "manage_resources", "manage_users", "manage_accounts", "everything"):
            self.assertEqual(states[kind], "granted: superuser", kind)
            self.assertTrue(self.permissions(result)[kind]["scope"]["isEverywhere"], kind)
        self.assertEqual({account["administers"] for account in result["accounts"]}, {"superuser"})
        self.ada.refresh_from_db()
        self.assertFalse(self.ada.is_superuser)

    def test_inactive(self):
        """A user who may not sign in has every permission blocked, and none of the others."""
        result = self.get(self.staff, self.ada, self.company, isActive="false", isAccountAdmin="true")
        states = self.states(result)
        self.assertEqual(states["own_resources"], "blocked: inactive")
        self.assertEqual(states["manage_resources"], "blocked: inactive")
        self.assertEqual(states["manage_users"], "denied: needs_staff")

    def test_accounts_that_the_user_may_not_see(self):
        """Staff see that Bob is in another account, but not which, and can't try to change him."""
        result = self.get(self.staff, self.bob)
        self.assertEqual(len(result["accounts"]), 1)
        self.assertEqual(result["hiddenAccounts"], 1)
        own = self.permissions(result)["own_resources"]["scope"]
        self.assertEqual(self.names(own), ["Company"])
        self.assertTrue(own["hasHidden"])
        self.assertNotIn(str(self.stranger.company_name), json.dumps(result))
        errors = self.get(self.staff, self.bob, status=HTTPStatus.BAD_REQUEST, role="staff")
        self.assertIn("You can't change some of these values.", errors["detail"])

    def test_refuses_what_the_user_could_not_save(self):
        """Settings that the user couldn't save are refused, so that they can't learn the effect of such a change."""
        bad_request = HTTPStatus.BAD_REQUEST
        errors = self.get(self.staff, self.ada, status=bad_request, role="superuser")
        self.assertIn("Only a superuser can make someone a superuser.", errors["detail"])
        errors = self.get(self.staff, self.staff, status=bad_request, role="user")
        self.assertIn("You can't change some of these values.", errors["detail"])
        errors = self.get(self.staff, self.ada, status=bad_request, role="owner")
        self.assertIn("Invalid request.", errors["detail"])

    def test_keeps_a_superuser(self):
        """The platform's only active superuser can't preview losing that role, because it couldn't be saved."""
        others = User.objects.filter(is_superuser=True, is_active=True).exclude(pk=self.superuser.pk)
        original = user_permission_map.check_superuser_remains
        with patch.object(user_permission_map, "check_superuser_remains", wraps=original) as check:
            if others.exists():
                self.get(self.superuser, self.superuser, role="staff")
            else:
                self.get(self.superuser, self.superuser, status=HTTPStatus.BAD_REQUEST, role="staff")
        check.assert_called_once()
        self.superuser.refresh_from_db()
        self.assertTrue(self.superuser.is_superuser)

    def test_names_at_most_a_few(self):
        """A scope names a limited number of accounts, and counts the others."""
        builder = user_permission_map.UserPermissionMapBuilder(self.ada, [], self.superuser)
        account_ids = list(Account.objects.values_list("pk", flat=True))
        scope = builder.scope(account_ids)
        self.assertEqual(len(scope.accounts), user_permission_map.MAX_PERMISSION_ACCOUNTS)
        self.assertEqual(scope.more, len(account_ids) - user_permission_map.MAX_PERMISSION_ACCOUNTS)
        self.assertEqual(scope.accounts[0].account_number, SMARTER_ACCOUNT_NUMBER)
        self.assertFalse(scope.has_hidden)

    def test_not_found(self):
        """A user whom the signed-in user may not find, or no user, is a 404."""
        self.get(self.staff, self.superuser, status=HTTPStatus.NOT_FOUND)
        client = Client()
        client.force_login(self.staff)
        response = client.get(self.url, {"user": "me"})
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_only_staff(self):
        """Any other user gets a 403."""
        self.get(self.ada, self.ada, status=HTTPStatus.FORBIDDEN)
