"""Test :class:`smarter.apps.core.platform.models.MetaDataModel`, with Account, a direct subclass."""

from smarter.apps.core.account.models import Account
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.platform.models import MetaDataModel
from smarter.common.exceptions import SmarterValueError


class TestMetaDataModel(TestAccountMixin):
    """
    Test how MetaDataModel finds a row by name, validates its version, renames it and represents it.

    MetaDataModel is abstract, so the tests use Account, a direct subclass, and the test account that
    :class:`~smarter.apps.core.account.tests.mixins.TestAccountMixin` creates. ``test_metadatamodel`` tests the cached
    lookups in more detail.
    """

    def test_get_cached_object_by_name(self):
        account = Account.get_cached_object(name=self.account.name, invalidate=True)
        self.assertEqual(account, self.account)
        with self.assertRaises(Account.DoesNotExist):
            Account.get_cached_object(name="not_an_account", invalidate=True)
        with self.assertRaises(Account.DoesNotExist):
            Account.get_cached_object()

    def test_validate_version(self):
        self.account.version = "not a version"
        try:
            with self.assertRaises(SmarterValueError):
                self.account.validate()
        finally:
            self.account.refresh_from_db()

    def test_rename(self):
        """Test that rename() saves the new name, which get_cached_object() then finds."""
        original = self.account.name
        self.addCleanup(lambda: Account.objects.filter(pk=self.account.pk).update(name=original))
        renamed = self.account.rename(f"{original}_renamed")
        self.assertEqual(Account.objects.get(pk=self.account.pk).name, f"{original}_renamed")
        self.assertIs(renamed, self.account)

    def test_properties(self):
        self.assertTrue(self.account.ready)
        self.assertEqual(self.account.rfc1034_compliant_name, self.account.name.lower().replace("_", "-"))
        # Account overrides __str__(), so MetaDataModel's own representations are called directly.
        self.assertEqual(MetaDataModel.__str__(self.account), f"{self.account.pk} {self.account.name}")
        self.assertIn(f"pk={self.account.pk} name={self.account.name}", MetaDataModel.__repr__(self.account))
        # repr() is written to logs too, so the company name is masked.
        self.assertEqual(
            repr(self.account),
            f"<Account pk={self.account.pk} account_number={self.account.account_number} "
            f"company_name={self.account.masked_company_name()}>",
        )
        self.assertNotIn(self.account.company_name, repr(self.account))
        self.assertIsNone(Account(name="").rfc1034_compliant_name)
