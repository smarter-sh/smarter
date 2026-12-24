"""The users and accounts that the tests of the Users page's apis share."""

from http import HTTPStatus
from unittest.mock import patch

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.models import Account, AccountContact, User, UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


class TestUserEditorBase(TestAccountMixin):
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
