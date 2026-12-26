"""Test the requests in a usage report and who may see them, :mod:`smarter.apps.core.account.reports.entries`."""

import uuid
from http import HTTPStatus
from typing import Optional

from django.db.models import QuerySet

from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.account.reports.charges import api_key_locator
from smarter.apps.core.account.reports.entries import (
    api_key_accounts,
    entry_account_counts,
    other_accounts_api_key_locators,
    visible_entries,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import SAMJournal

from .factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from .mixins import TestAccountMixin


class TestEntriesOfAUserOfTwoAccounts(TestAccountMixin):
    """
    Test which account the requests of a user of two accounts belong to.

    A company's IT staff, for instance, belong to each department. A request belongs to the account of the API key that
    sent it: that account's administrators see it, and its usage is counted there. A request without a key, or with a
    deleted one, is the user's, and is seen in both accounts. The class gives one staff user a profile and a key in each
    of two accounts, and records four requests: one with each key, one without a key, and one with a deleted key.
    """

    other_account: Account
    other_owner: User
    other_owner_profile: UserProfile
    member: User
    member_profile: UserProfile
    member_other_profile: UserProfile
    key_here: SmarterAuthToken
    key_there: SmarterAuthToken
    deleted_key_locator: str
    entry_here: SAMJournal
    entry_there: SAMJournal
    entry_without_key: SAMJournal
    entry_deleted_key: SAMJournal

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_owner, cls.other_account, cls.other_owner_profile = mortal_user_factory()
        cls.member, _, cls.member_profile = mortal_user_factory(account=cls.account)
        # staff administer each account that they belong to, and only administrators hold API keys.
        cls.member.is_staff = True
        cls.member.save()
        cls.member_other_profile = UserProfile.objects.create(user=cls.member, account=cls.other_account)
        cls.key_here = cls.create_key(cls.member_profile, "test_entries_here")
        cls.key_there = cls.create_key(cls.member_other_profile, "test_entries_there")
        cls.deleted_key_locator = api_key_locator(str(uuid.uuid4()))
        cls.entry_here = cls.create_entry(cls.key_here.record_locator)
        cls.entry_there = cls.create_entry(cls.key_there.record_locator)
        cls.entry_without_key = cls.create_entry("")
        cls.entry_deleted_key = cls.create_entry(cls.deleted_key_locator)

    @classmethod
    def tearDownClass(cls):
        try:
            keys = [cls.entry_here.pk, cls.entry_there.pk, cls.entry_without_key.pk, cls.entry_deleted_key.pk]
            SAMJournal.objects.filter(pk__in=keys).delete()
            SmarterAuthToken.objects.filter(pk__in=[cls.key_here.pk, cls.key_there.pk]).delete()
            cls.member_other_profile.delete()
            factory_account_teardown(cls.member, None, cls.member_profile)
            factory_account_teardown(cls.other_owner, cls.other_account, cls.other_owner_profile)
        finally:
            super().tearDownClass()

    @classmethod
    def create_key(cls, user_profile: UserProfile, name: str) -> SmarterAuthToken:
        """Create a Smarter API key, issued in a profile's account."""
        record, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=user_profile,
            user=user_profile.user,
            name=name,
            description="A Smarter API key, for unit testing.",
            is_active=True,
        )
        return record

    @classmethod
    def create_entry(cls, locator: str) -> SAMJournal:
        """Record a request of the member's to a Proxy, sent with the key of this locator, or with none."""
        retval = SAMJournal.objects.create_entry(
            user=cls.member,
            thing=SmarterJournalThings.PROXY.value,
            command=SmarterJournalCliCommands.PASSTHROUGH.value,
            request={},
            response={},
            status_code=HTTPStatus.OK,
            api_key_locator=locator,
        )
        return retval

    def entries(self) -> QuerySet[SAMJournal]:
        """Return this class's entries, and no others."""
        keys = [self.entry_here.pk, self.entry_there.pk, self.entry_without_key.pk, self.entry_deleted_key.pk]
        retval = SAMJournal.objects.filter(pk__in=keys)
        return retval

    def visible_keys(self, user_profile: UserProfile) -> set[str]:
        """Return the keys of the entries that an account administrator sees, in a profile's account."""
        visible = visible_entries(self.entries(), user_profile, "account")
        retval = set(visible.values_list("key", flat=True))
        return retval

    def test_other_accounts_keys(self):
        """For each account, the member's key in the other account is another account's key."""
        self.assertIn(self.key_there.record_locator, other_accounts_api_key_locators(self.account.pk))
        self.assertNotIn(self.key_here.record_locator, other_accounts_api_key_locators(self.account.pk))
        self.assertIn(self.key_here.record_locator, other_accounts_api_key_locators(self.other_account.pk))

    def test_this_accounts_administrator(self):
        """This account's administrator sees the requests of this account's key, and the user's own."""
        expected = {self.entry_here.pk, self.entry_without_key.pk, self.entry_deleted_key.pk}
        self.assertEqual(self.visible_keys(self.user_profile), expected)

    def test_the_other_accounts_administrator(self):
        """The other account's administrator sees the requests of the other account's key, and the user's own."""
        expected = {self.entry_there.pk, self.entry_without_key.pk, self.entry_deleted_key.pk}
        self.assertEqual(self.visible_keys(self.other_owner_profile), expected)

    def test_api_key_accounts(self):
        """Each existing key's account is its profile's; a deleted key has none."""
        locators = [self.key_here.record_locator, self.key_there.record_locator, self.deleted_key_locator]
        accounts = api_key_accounts(locators)
        expected = {self.key_here.record_locator: self.account.pk, self.key_there.record_locator: self.other_account.pk}
        self.assertEqual(accounts, expected)

    def test_entry_account_counts(self):
        """A request with a key counts for the key's account; one without, or with a deleted key, for the first."""
        counts: dict[Optional[int], tuple[int, int]] = entry_account_counts(self.entries())
        self.assertEqual(counts, {self.account.pk: (3, 0), self.other_account.pk: (1, 0)})
