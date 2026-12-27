"""
Test the account app's model admins, :mod:`smarter.apps.core.account.admin`.

Each admin that the restricted admin site registers for the account app returns its queryset and permissions to a
superuser, a staff user and an ordinary user.
"""

from decimal import Decimal
from unittest.mock import MagicMock

from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory

from smarter.apps.core.account import admin as account_admin
from smarter.apps.core.account.models import (
    Account,
    AccountContact,
    ChargeTypes,
    LLMPrices,
    LLMPriceSource,
    UserProfile,
)
from smarter.apps.core.secret.models import Secret

from .factories import mortal_user_factory
from .mixins import TestAccountMixin


class TestAccountAdmin(TestAccountMixin):
    """
    Test which rows each role sees and changes in the account app's admins.

    A superuser sees and changes every account. Staff can't change an account or a user profile in the admin, and change
    only the users of their own account. ``smarter_filter_queryset_for_user_profile()`` gives an ordinary user their own
    Secrets and those of the account's admin. The class makes a second user of the test account a staff user, and the
    tests call the admins' methods with a request for each user.
    """

    staff_user: User
    staff_user_profile: UserProfile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()

    @classmethod
    def tearDownClass(cls):
        User.objects.filter(pk=cls.staff_user.pk).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        self.admins = [
            model_admin
            for model, model_admin in account_admin.smarter_restricted_admin_site._registry.items()  # pylint: disable=protected-access
            if model._meta.app_label == "account" or model in (User,)
        ]

    def request(self, user):
        request = self.factory.get("/admin/")
        request.user = user
        return request

    def test_registered(self):
        self.assertGreaterEqual(len(self.admins), 9)

    def test_querysets_and_permissions(self):
        """Every admin returns its queryset and permissions for each role without an error."""
        for user in (self.admin_user, self.staff_user, self.non_admin_user):
            request = self.request(user)
            for model_admin in self.admins:
                with self.subTest(admin=type(model_admin).__name__, user=user.username):
                    list(model_admin.get_queryset(request)[:5])
                    model_admin.has_module_permission(request)
                    model_admin.has_view_permission(request)
                    model_admin.has_add_permission(request)
                    model_admin.has_change_permission(request)
                    model_admin.has_delete_permission(request)
                    model_admin.get_readonly_fields(request)

    def test_only_a_superuser_changes_accounts(self):
        """Staff can't change their own account in the admin, nor on the web console's Account page."""
        records = {Account: self.account, UserProfile: self.staff_user_profile}
        registry = account_admin.smarter_restricted_admin_site._registry  # pylint: disable=protected-access
        for model, record in records.items():
            model_admin = registry[model]
            with self.subTest(model=model.__name__):
                self.assertTrue(model_admin.has_change_permission(self.request(self.admin_user), record))
                self.assertFalse(model_admin.has_change_permission(self.request(self.staff_user), record))

    def test_an_account_number_never_changes(self):
        """The number is read-only once the account exists, for a superuser too."""
        model_admin = account_admin.smarter_restricted_admin_site._registry[Account]  # pylint: disable=W0212
        request = self.request(self.admin_user)
        self.assertIn("account_number", model_admin.get_readonly_fields(request, self.account))
        self.assertNotIn("account_number", model_admin.get_readonly_fields(request))

    def test_superuser_sees_every_account(self):
        account_admin_instance = account_admin.smarter_restricted_admin_site._registry[
            Account
        ]  # pylint: disable=protected-access
        qs = account_admin_instance.get_queryset(self.request(self.admin_user))
        self.assertEqual(qs.count(), Account.objects.count())

    def test_filter_for_roles(self):
        """A superuser gets every row, and an ordinary user their own Secrets and the account admin's."""
        contact = AccountContact.objects.create(
            account=self.account, email="test_admin_contact@example.com", first_name="A", last_name="B", welcomed=True
        )
        self.addCleanup(contact.delete)
        qs = UserProfile.objects.all()
        flt = account_admin.smarter_filter_queryset_for_user_profile
        self.assertEqual(flt(self.user_profile, qs).count(), qs.count())
        self.assertEqual(list(flt(self.staff_user_profile, UserProfile.objects.none())), [])
        # a model without a user_profile field, for a staff user and a customer.
        self.assertEqual(flt(self.staff_user_profile, AccountContact.objects.all()).count(), 0)
        self.assertEqual(flt(self.non_admin_user_profile, AccountContact.objects.all()).count(), 0)
        self.assertEqual(flt(self.staff_user_profile, qs, user_profile_filter=None).count(), 0)
        self.assertEqual(flt(self.non_admin_user_profile, qs, user_profile_filter=None).count(), 0)
        # a customer sees their own secrets, and their account admin's.
        mine = Secret.objects.create(
            user_profile=self.non_admin_user_profile, name="test_admin_mine", encrypted_value=Secret.encrypt("a")
        )
        shared = Secret.objects.create(
            user_profile=self.user_profile, name="test_admin_shared", encrypted_value=Secret.encrypt("b")
        )
        self.addCleanup(Secret.objects.filter(pk__in=[mine.pk, shared.pk]).delete)
        visible = flt(self.non_admin_user_profile, Secret.objects.all())
        self.assertIn(mine, visible)
        self.assertIn(shared, visible)
        visible = flt(self.non_admin_user_profile, Secret.objects.all(), account_filter="user_profile__account")
        self.assertIn(mine, visible)
        self.assertEqual(
            flt(self.non_admin_user_profile, Secret.objects.all(), account_filter="not_a_field").count(), 0
        )
        self.assertEqual(flt(self.staff_user_profile, Secret.objects.all()).count(), 0)

    def test_filter_without_user_profile(self):
        self.assertEqual(account_admin.smarter_filter_queryset_for_user_profile(None, Account.objects.all()).count(), 0)  # type: ignore[arg-type]

    def test_user_admin(self):
        """Test that staff may change only the users of their own account, and only superusers may delete users."""
        user_admin = account_admin.smarter_restricted_admin_site._registry[User]  # pylint: disable=protected-access
        assert isinstance(user_admin, account_admin.RestrictedUserAdmin)
        staff = self.request(self.staff_user)
        self.assertTrue(user_admin.has_change_permission(staff, self.non_admin_user))
        self.assertFalse(user_admin.has_change_permission(staff, None))
        self.assertFalse(user_admin.has_delete_permission(staff))
        self.assertTrue(user_admin.has_delete_permission(self.request(self.admin_user)))
        self.assertFalse(user_admin.has_change_permission(self.request(self.non_admin_user), self.non_admin_user))
        self.assertFalse(user_admin.has_delete_permission(self.request(AnonymousUser())))
        self.assertFalse(user_admin.has_add_permission(staff))
        self.assertEqual(user_admin.profile_account(self.non_admin_user), self.account)
        users = user_admin.get_queryset(staff)
        self.assertIn(self.non_admin_user, users)

    def test_anonymous(self):
        request = self.request(AnonymousUser())
        user_profile_admin = account_admin.smarter_restricted_admin_site._registry[
            UserProfile
        ]  # pylint: disable=protected-access
        self.assertEqual(user_profile_admin.get_queryset(request).count(), 0)
        self.assertEqual(user_profile_admin.get_queryset(self.request(self.staff_user)).count(), 0)

    def test_user_profile_membership_is_read_only(self):
        """The user and the account can be chosen for a new profile, and not changed for an existing one."""
        user_profile_admin = account_admin.smarter_restricted_admin_site._registry[
            UserProfile
        ]  # pylint: disable=protected-access
        request = self.request(self.admin_user)
        fields_of_new_profile = user_profile_admin.get_readonly_fields(request)
        self.assertNotIn("user", fields_of_new_profile)
        self.assertNotIn("account", fields_of_new_profile)
        fields_of_saved_profile = user_profile_admin.get_readonly_fields(request, self.staff_user_profile)
        self.assertIn("user", fields_of_saved_profile)
        self.assertIn("account", fields_of_saved_profile)

    def test_llm_prices_admin(self):
        """A price that a person changes is marked as theirs, unless they also chose its source."""
        prices_admin = account_admin.smarter_restricted_admin_site._registry[
            LLMPrices
        ]  # pylint: disable=protected-access
        assert isinstance(prices_admin, account_admin.LLMPricesAdmin)
        provider = f"test_provider_{self.hash_suffix}"
        self.addCleanup(LLMPrices.objects.filter(provider=provider).delete)
        price = LLMPrices.objects.create(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=provider,
            model="test-model",
            price=Decimal("1"),
            source=LLMPriceSource.CATALOG,
        )
        request = self.request(self.admin_user)
        cases = (
            (["price"], LLMPriceSource.CATALOG, LLMPriceSource.HUMAN),
            (["input_price", "source"], LLMPriceSource.LLM, LLMPriceSource.LLM),
            (["source_url"], LLMPriceSource.CATALOG, LLMPriceSource.CATALOG),
        )
        for changed_data, source, expected in cases:
            with self.subTest(changed_data=changed_data):
                price.source = source
                prices_admin.save_model(request, price, MagicMock(changed_data=changed_data), True)
                price.refresh_from_db()
                self.assertEqual(price.source, expected)
