# pylint: disable=wrong-import-position
"""Test the Account model and get_resolved_user()."""

from unittest.mock import MagicMock

from django.utils.functional import SimpleLazyObject

from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    get_resolved_user,
)
from smarter.common.utils import hash_factory

# our stuff
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

logger = logging.getSmarterLogger(__name__)


class TestAccount(SmarterTestBase):
    """
    Test creating, changing and caching an Account, and giving a user a profile in one.

    Saving an account refreshes its cached copy, which ``UserProfile.cached_account`` reads. The class creates one user,
    and each test creates an account and deletes it.
    """

    user: User
    company_name: str

    @classmethod
    def setUpClass(cls):
        """Create the user whose profile a test creates."""
        super().setUpClass()
        logger.debug("called.")
        hashed_slug = hash_factory()
        username = cls.name
        email = f"test-{hashed_slug}@mail.com"
        first_name = f"TestAdminFirstName_{hashed_slug}"
        last_name = f"TestAdminLastName_{hashed_slug}"
        cls.user = User.objects.create_user(
            email=email, first_name=first_name, last_name=last_name, username=username, password="12345"
        )
        cls.company_name = "Test Company"

    @classmethod
    def tearDownClass(cls):
        """Delete the class's user."""
        logger.debug("called.")
        cls.user.delete()
        super().tearDownClass()

    def test_create(self):
        """An account is created with its contact details, and deleted."""
        account = Account.objects.create(
            name=self.hash_suffix + self.company_name.lower().replace(" ", "_").replace("-", "_")
            or "default_account_name",
            company_name=self.company_name,
            phone_number="1234567890",
            address1="123 Test St",
            address2="Apt 1",
            city="Test City",
            state="TX",
            postal_code="12345",
        )

        account.delete()

    def test_update(self):
        """A change of company name is saved, and the other fields keep their values."""
        account = Account.objects.create(
            name=self.hash_suffix + self.company_name.lower().replace(" ", "_").replace("-", "_")
            or "default_account_name",
            company_name=self.company_name,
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

    def test_save_invalidates_cached_account(self):
        """Saving an account invalidates its cached copy, which UserProfile.cached_account reads."""
        account = Account.objects.create(
            name=self.hash_suffix + "_cache", company_name=self.company_name, phone_number="1234567890"
        )
        self.addCleanup(account.delete)
        self.assertEqual(Account.get_cached_object(pk=account.pk).phone_number, "1234567890")

        # a queryset update bypasses save(), so the cached copy is still read.
        Account.objects.filter(pk=account.pk).update(phone_number="0987654321")
        self.assertEqual(Account.get_cached_object(pk=account.pk).phone_number, "1234567890")

        account.refresh_from_db()
        account.save()
        self.assertEqual(Account.get_cached_object(pk=account.pk).phone_number, "0987654321")
        self.assertEqual(Account.get_cached_object(account_number=account.account_number).phone_number, "0987654321")

    def test_account_with_profile(self):
        """A UserProfile connects a user to an account."""
        account = Account.objects.create(
            name=self.hash_suffix + self.company_name.lower().replace(" ", "_").replace("-", "_")
            or "default_account_name",
            company_name=self.company_name,
            phone_number="1234567890",
            address1="123 Test St",
            address2="Apt 1",
            city="Test City",
            state="TX",
            postal_code="12345",
        )

        profile = UserProfile.objects.create(
            name=self.user.username,
            user=self.user,
            account=account,
            is_test=True,
        )

        self.assertEqual(profile.account, account)
        self.assertEqual(profile.user, self.user)

        profile.delete()
        account.delete()


class TestGetResolvedUser(SmarterTestBase):
    """
    Test that get_resolved_user() returns the user inside a SimpleLazyObject.

    Django's authentication middleware sets ``request.user`` to such an object. A user that isn't wrapped is returned as
    it is. The users are mocks, so nothing is read from the database.
    """

    def test_returns_wrapped_for_simplelazyobject(self):
        fake_user = MagicMock()
        lazy_user = SimpleLazyObject(lambda: fake_user)
        # Force evaluation so _wrapped is set
        _ = lazy_user.username  # Access any attribute to trigger evaluation
        result = get_resolved_user(lazy_user)
        self.assertIs(result, fake_user)

    def test_returns_user_directly(self):
        fake_user = MagicMock()
        result = get_resolved_user(fake_user)
        self.assertIs(result, fake_user)
