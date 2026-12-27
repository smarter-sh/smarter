# pylint: disable=wrong-import-position
"""Test an Account together with the profile of an existing user."""

from smarter.apps.core.account.models import Account, UserProfile

# our stuff
from smarter.apps.core.account.tests.mixins import TestAccountMixin


class TestAccount(TestAccountMixin):
    """
    Test that an existing user is given a profile in a new account, and that an account can be changed.

    The user is the test account's non-admin user. ``test_account`` tests the same operations with a user of its own.
    """

    def test_create(self):
        """A UserProfile connects the non-admin user to a second account."""

        account = Account.objects.create(
            name=self.hash_suffix + "Test Company".lower().replace(" ", "_").replace("-", "_")
            or "default_account_name",
            company_name="Test Company",
            phone_number="1234567890",
            address1="123 Test St",
            address2="Apt 1",
            city="Test City",
            state="TX",
            postal_code="12345",
        )

        profile = UserProfile.objects.create(
            name=self.non_admin_user.username,
            user=self.non_admin_user,
            account=account,
            is_test=True,
        )

        self.assertEqual(profile.account, account)
        self.assertEqual(profile.user, self.non_admin_user)

        profile.delete()
        account.delete()

    def test_update(self):
        """A change of company name is saved, and the other fields keep their values."""

        account = Account.objects.create(
            name=self.hash_suffix + "Test Company".lower().replace(" ", "_").replace("-", "_")
            or "default_account_name",
            company_name="Test Company",
            phone_number="1234567890",
            address1="123 Test St",
            address2="Apt 1",
            city="Test City",
            state="TX",
            postal_code="12345",
        )

        account_to_update = Account.objects.get(id=account.id)  # type: ignore[assignment]
        account_to_update.company_name = "New Company"
        account_to_update.save()

        self.assertEqual(account_to_update.company_name, "New Company")
        self.assertEqual(account_to_update.phone_number, "1234567890")
        self.assertEqual(account_to_update.address1, "123 Test St")
        self.assertEqual(account_to_update.account_number, account.account_number)

        account.delete()
