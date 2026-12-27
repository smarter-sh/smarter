# pylint: disable=wrong-import-position
"""Test MetaDataModel's tags and its cached lookups by primary key and name."""

from logging import ERROR
from unittest.mock import patch

from django.db.models.query import QuerySet

from smarter.apps.core.account.models import Account
from smarter.apps.core.account.tests.test_account_mixin import TestAccountMixin
from smarter.apps.core.platform import models as metadata_model

# our stuff
from smarter.lib import logging
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

logger = logging.getSmarterLogger(__name__)


class TestMetaDataModel(TestAccountMixin):
    """
    Test that MetaDataModel's cached lookups find a row, and never return it under an old name.

    MetaDataModel is abstract, so the tests use Account, a subclass. Two rows may share a name, renaming a row
    invalidates the cached lookup of its old name, and the unfiltered list isn't cached.
    """

    def test_tags_list(self):
        """``tags_list`` returns the names of the row's tags."""

        tags = [tag.name for tag in self.account.tags.all()]

        for tag in self.account.tags_list:
            self.assertIn(tag, tags)

    def test_get_cached_object(self):
        """A row is found by primary key and by name, whether or not the cache is invalidated first."""

        cached_account = Account.get_cached_object(pk=self.account.pk, invalidate=True)  # type: ignore
        self.assertIsInstance(cached_account, Account)
        self.assertEqual(cached_account.pk, self.account.pk)  # type: ignore

        cached_account = Account.get_cached_object(pk=self.account.pk)
        self.assertIsInstance(cached_account, Account)
        self.assertEqual(cached_account.pk, self.account.pk)  # type: ignore

        cached_account = Account.get_cached_object(name=cached_account.name, user_profile=self.user_profile, invalidate=True)  # type: ignore
        self.assertIsInstance(cached_account, Account)
        self.assertEqual(cached_account.pk, self.account.pk)  # type: ignore

        cached_account = Account.get_cached_object(name=cached_account.name, user_profile=self.user_profile)  # type: ignore
        self.assertIsInstance(cached_account, Account)
        self.assertEqual(cached_account.pk, self.account.pk)  # type: ignore

    def test_get_cached_objects(self):
        """The list of all rows includes the test account, whether or not the cache is invalidated first."""

        cached_accounts = Account.get_cached_objects(invalidate=True)  # type: ignore
        self.assertIsInstance(cached_accounts, QuerySet)
        self.assertIn(self.account, cached_accounts)

        cached_accounts = Account.get_cached_objects()  # type: ignore
        self.assertIsInstance(cached_accounts, QuerySet)
        self.assertIn(self.account, cached_accounts)

    def test_save_with_a_shared_name(self):
        """A row whose name another row shares, e.g. one user's profiles in several accounts, saves again."""
        shared_name = f"shared_{self.hash_suffix}"
        first = Account.objects.create(name=shared_name, company_name="First")
        self.addCleanup(Account.objects.filter(pk=first.pk).delete)
        second = Account.objects.create(name=shared_name, company_name="Second")
        self.addCleanup(Account.objects.filter(pk=second.pk).delete)
        capture = WrappedLoggerCapture(self, metadata_model.logger)
        second.company_name = "Second, renamed"
        second.save()
        self.assertEqual(Account.objects.get(pk=second.pk).company_name, "Second, renamed")
        # the invalidation expects the shared name, so it is not an error (#1133).
        self.assertEqual(capture.messages(ERROR), [])

    def test_rename_invalidates_the_old_name(self):
        """After a rename, the old name no longer finds the row in the cache."""
        old_name = self.account.name
        new_name = f"renamed_{self.hash_suffix}"
        account = Account.objects.get(pk=self.account.pk)
        self.assertEqual(Account.get_cached_object(name=old_name).pk, account.pk)  # type: ignore
        account.name = new_name
        account.save()
        self.addCleanup(Account.objects.filter(pk=account.pk).update, name=old_name)
        self.addCleanup(Account.invalidate_cached_name, new_name)
        with self.assertRaises(Account.DoesNotExist):
            Account.get_cached_object(name=old_name)  # type: ignore
        self.assertEqual(Account.get_cached_object(name=new_name).pk, account.pk)  # type: ignore

    def test_the_unfiltered_list_is_not_cached(self):
        """The unfiltered list reads the database, so a new row is in it immediately."""
        with patch("smarter.lib.django.models.timestamped_model.cache_results") as cache_results:
            accounts = Account.get_cached_objects()  # type: ignore
        cache_results.assert_not_called()
        self.assertIn(self.account, accounts)
