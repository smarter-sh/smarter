"""
Test a resource's usage from the charges of the requests that used it, :mod:`smarter.apps.core.account.reports.charges`.

The charges are those that a real request makes, by :func:`~smarter.apps.core.account.tasks.billing.create_charge`: one
per resource that the request is charged to (a Provider, the user, the account and the Smarter API key), each with the
request's journal key and the record locator of a real row.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Optional

from django.utils import timezone

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.models import (
    Account,
    AggregatedCharges,
    Charge,
    ChargeTypes,
    UserProfile,
)
from smarter.apps.core.account.reports.charges import (
    ACCOUNT_COLUMN,
    API_KEY_COLUMN,
    USER_COLUMN,
    DayTotals,
    ResolvedAccount,
    ResolvedApiKey,
    ResolvedUser,
    annotate_siblings,
    api_key_filter_locator,
    api_key_id,
    api_key_locator,
    charge_sums,
    charges_of_api_key,
    charges_of_user,
    grouped,
    locator_id,
    model_charges,
    resolve_accounts,
    resolve_api_keys,
    resolve_users,
    resource_daily_totals,
    totals_of,
    visible_charges,
)
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.lib import logging
from smarter.lib.reports.contract import NO_API_KEY
from smarter.lib.reports.periods import UsageQueryError, range_bounds

from .factories import (
    admin_user_factory,
    factory_account_teardown,
)
from .mixins import TestAccountMixin

logger = logging.getSmarterLogger(__name__)

GPT = "gpt-4o"
CLAUDE = "claude-sonnet"


def charge_request(
    locators: list[str],
    journal_key: Optional[str],
    total_cost: str,
    model: str = GPT,
    charge_type: str = ChargeTypes.PROMPT_COMPLETION.value,
) -> None:
    """Charge one request to each of its resources, with the same tokens, cost and key, as ``create_charge()`` does."""
    for resource_locator in locators:
        create_charge(
            resource_locator=resource_locator,
            charge_type=charge_type,
            prompt_tokens=3,
            completion_tokens=2,
            total_tokens=5,
            total_cost=total_cost,
            model=model,
            journal_key=journal_key,
        )


class TestReportsCharges(TestAccountMixin):
    """
    Test that a Provider's charges are joined to the user, account and Smarter API key of each request.

    The charges of one request have the same journal key, so the Provider's charge finds the others by it. Which charges
    a user sees, and every total by user or by model, depend on that join. The class charges four requests to the
    Provider:

    - ``admin_key``: the admin user's, with a Smarter API key, $0.30;
    - ``mortal_key``: the non-admin user's, in the same account, without a key, $0.20;
    - ``other_key``: of a user of another account, for a model without a price: tokens, but no cost;
    - an unjournaled request of the admin user's, without a key, $0.10, whose charges can't be joined.

    There is also a plugin's charge with the admin request's key, which :func:`model_charges` leaves out.
    """

    provider: Provider
    daily_provider: Provider
    api_key: SmarterAuthToken
    other_user: object
    other_account: Account
    other_profile: UserProfile
    admin_key: str
    mortal_key: str
    other_key: str
    locators: list[str]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_user, cls.other_account, cls.other_profile = admin_user_factory()
        cls.provider = Provider.objects.create(name=f"test_provider_{cls.hash_suffix}", user_profile=cls.user_profile)
        cls.daily_provider = Provider.objects.create(
            name=f"test_daily_provider_{cls.hash_suffix}", user_profile=cls.user_profile
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=cls.user_profile,
            user=cls.admin_user,
            name=f"test_reports_charges_{cls.hash_suffix}",
            description="test_reports_charges",
        )
        cls.admin_key = new_journal_key()
        cls.mortal_key = new_journal_key()
        cls.other_key = new_journal_key()
        provider_locator = cls.provider.record_locator
        cls.locators = [
            provider_locator,
            cls.daily_provider.record_locator,
            cls.user_profile.record_locator,
            cls.non_admin_user_profile.record_locator,
            cls.other_profile.record_locator,
            cls.account.record_locator,
            cls.other_account.record_locator,
            cls.api_key.record_locator,
        ]
        charge_request(
            [provider_locator, cls.user_profile.record_locator, cls.account.record_locator, cls.api_key.record_locator],
            cls.admin_key,
            "0.30",
        )
        charge_request(
            [provider_locator, cls.non_admin_user_profile.record_locator, cls.account.record_locator],
            cls.mortal_key,
            "0.20",
        )
        charge_request(
            [provider_locator, cls.other_profile.record_locator, cls.other_account.record_locator],
            cls.other_key,
            "0",
            model=CLAUDE,
        )
        charge_request([provider_locator, cls.user_profile.record_locator, cls.account.record_locator], None, "0.10")
        charge_request([provider_locator], cls.admin_key, "0.05", charge_type=ChargeTypes.PLUGIN.value)

    @classmethod
    def tearDownClass(cls):
        try:
            Charge.objects.filter(resource_locator__in=cls.locators).delete()
            AggregatedCharges.objects.filter(resource_locator__in=cls.locators).delete()
            cls.api_key.delete()
            cls.daily_provider.delete()
            cls.provider.delete()
            factory_account_teardown(cls.other_user, cls.other_account, cls.other_profile)  # type: ignore[arg-type]
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("Error deleting the charges' fixtures: %s", type(e).__name__)
        super().tearDownClass()

    def provider_charges(self):
        """Return the Provider's model charges of the last and the next day, annotated by ``annotate_siblings()``."""
        today = timezone.now().date()
        first_time, after_last_time = range_bounds(today - timedelta(days=1), today + timedelta(days=1))
        charges = model_charges(self.provider.record_locator, first_time, after_last_time)
        retval = annotate_siblings(charges)
        return retval

    def journal_keys(self, charges) -> set[Optional[str]]:
        """Return the journal keys of some charges."""
        retval = set(charges.values_list("journal_key", flat=True))
        return retval

    def test_model_charges_are_completions_in_the_range(self):
        """A plugin's charge, and a charge outside the range, are left out."""
        charges = self.provider_charges()
        self.assertEqual(charges.count(), 4)
        self.assertEqual(self.journal_keys(charges), {self.admin_key, self.mortal_key, self.other_key, None})
        long_ago = timezone.now() - timedelta(days=400)
        old_charges = model_charges(self.provider.record_locator, long_ago, long_ago + timedelta(days=1))
        self.assertFalse(old_charges.exists())

    def test_annotate_siblings(self):
        """Each charge has the locators of its request's user, account and API key; an unjournaled one, none."""
        rows = self.provider_charges().values("journal_key", USER_COLUMN, ACCOUNT_COLUMN, API_KEY_COLUMN)
        by_key = {row["journal_key"]: row for row in rows}
        self.assertEqual(by_key[self.admin_key][USER_COLUMN], self.user_profile.record_locator)
        self.assertEqual(by_key[self.admin_key][ACCOUNT_COLUMN], self.account.record_locator)
        self.assertEqual(by_key[self.admin_key][API_KEY_COLUMN], self.api_key.record_locator)
        self.assertEqual(by_key[self.mortal_key][USER_COLUMN], self.non_admin_user_profile.record_locator)
        self.assertEqual(by_key[self.mortal_key][ACCOUNT_COLUMN], self.account.record_locator)
        self.assertIsNone(by_key[self.mortal_key][API_KEY_COLUMN])
        self.assertEqual(by_key[self.other_key][ACCOUNT_COLUMN], self.other_account.record_locator)
        unjournaled = by_key[None]
        self.assertEqual(
            (unjournaled[USER_COLUMN], unjournaled[ACCOUNT_COLUMN], unjournaled[API_KEY_COLUMN]), (None, None, None)
        )

    def test_visible_charges_of_each_scope(self):
        """All charges for 'all'; the account's requests for 'account'; the user's own for 'own'."""
        charges = self.provider_charges()
        all_charges = visible_charges(charges, self.user_profile, "all")
        self.assertEqual(all_charges.count(), 4)
        account_charges = visible_charges(charges, self.user_profile, "account")
        self.assertEqual(self.journal_keys(account_charges), {self.admin_key, self.mortal_key})
        own_charges = visible_charges(charges, self.non_admin_user_profile, "own")
        self.assertEqual(self.journal_keys(own_charges), {self.mortal_key})
        other_charges = visible_charges(charges, self.other_profile, "account")
        self.assertEqual(self.journal_keys(other_charges), {self.other_key})

    def test_charges_of_user(self):
        """No user is every charge; a user is that user's requests; a user that doesn't exist, none."""
        charges = self.provider_charges()
        self.assertEqual(charges_of_user(charges, None).count(), 4)
        mortal_charges = charges_of_user(charges, self.non_admin_user_profile.pk)
        self.assertEqual(self.journal_keys(mortal_charges), {self.mortal_key})
        self.assertFalse(charges_of_user(charges, self.missing_id(UserProfile)).exists())

    def test_charges_of_api_key(self):
        """No filter is every charge; 'none' the requests without a key; a key id its requests; else an error."""
        charges = self.provider_charges()
        self.assertEqual(charges_of_api_key(charges, None).count(), 4)
        keyless = charges_of_api_key(charges, NO_API_KEY)
        self.assertEqual(self.journal_keys(keyless), {self.mortal_key, self.other_key, None})
        keyed = charges_of_api_key(charges, str(self.api_key.key_id))
        self.assertEqual(self.journal_keys(keyed), {self.admin_key})
        unknown = charges_of_api_key(charges, str(uuid.uuid4()))
        self.assertFalse(unknown.exists())
        with self.assertRaises(UsageQueryError):
            charges_of_api_key(charges, "not-a-key-id")
        with self.assertRaises(UsageQueryError):
            api_key_filter_locator("")

    def test_grouped_by_user(self):
        """Each user has one row, the costliest first, and the unpriced request counts its tokens at no cost."""
        rows = grouped(self.provider_charges(), USER_COLUMN)
        summary = [(row[USER_COLUMN], row["requests"], row["cost"], row["unpriced_requests"]) for row in rows]
        self.assertEqual(
            summary,
            [
                (self.user_profile.record_locator, 1, Decimal("0.30"), 0),
                (self.non_admin_user_profile.record_locator, 1, Decimal("0.20"), 0),
                (None, 1, Decimal("0.10"), 0),
                (self.other_profile.record_locator, 1, Decimal("0"), 1),
            ],
        )
        self.assertEqual(rows[-1]["token_sum"], 5)

    def test_grouped_by_model(self):
        """The charges keep their model, so they group by it."""
        rows = grouped(self.provider_charges(), "model")
        summary = [(row["model"], row["requests"], row["cost"], row["token_sum"]) for row in rows]
        self.assertEqual(summary, [(GPT, 3, Decimal("0.60"), 15), (CLAUDE, 1, Decimal("0"), 5)])

    def test_charge_sums_and_totals_of(self):
        """The totals of every charge, with the unpriced request counted, and zeros for no charges."""
        row = self.provider_charges().aggregate(**charge_sums())
        totals = totals_of(row)
        self.assertEqual(
            totals,
            {
                "requests": 4,
                "prompt_tokens": 12,
                "completion_tokens": 8,
                "total_tokens": 20,
                "cost": 0.6,
                "unpriced_requests": 1,
            },
        )
        self.assertIsInstance(totals["cost"], float)
        empty_row = self.provider_charges().none().aggregate(**charge_sums())
        empty = totals_of(empty_row)
        self.assertEqual(
            empty,
            {
                "requests": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "cost": 0.0,
                "unpriced_requests": 0,
            },
        )

    def test_resource_daily_totals(self):
        """Aggregated hours and unaggregated charges are added; a kept, aggregated charge is not counted again."""
        resource_locator = self.daily_provider.record_locator
        noon = timezone.localtime(timezone.now()).replace(hour=12, minute=0, second=0, microsecond=0)
        today = noon.date()
        open_key = new_journal_key()
        kept_key = new_journal_key()
        later_key = new_journal_key()
        charge_request([resource_locator], open_key, "0.25")
        charge_request([resource_locator], kept_key, "0.50")
        charge_request([resource_locator], later_key, "1.00")
        Charge.objects.filter(resource_locator=resource_locator).update(created_at=noon)
        # the kept charge was aggregated into this hour, with one more request whose charge was deleted.
        Charge.objects.filter(journal_key=kept_key).update(aggregated_at=noon)
        Charge.objects.filter(journal_key=later_key).update(created_at=noon + timedelta(days=1))
        AggregatedCharges.objects.create(
            resource_locator=resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=noon.year,
            month=noon.month,
            day=noon.day,
            hour=noon.hour,
            records=2,
            prompt_tokens=6,
            completion_tokens=4,
            total_tokens=10,
            total_cost=Decimal("0.75"),
        )

        totals = resource_daily_totals(resource_locator, today - timedelta(days=1), today)
        self.assertEqual(
            totals,
            {
                today: DayTotals(
                    requests=3,
                    prompt_tokens=9,
                    completion_tokens=6,
                    total_tokens=15,
                    cost=Decimal("1.00"),
                )
            },
        )

    def test_locator_id(self):
        """A record locator gives its row's id, and None if it is missing or can't be decoded."""
        self.assertEqual(locator_id(UserProfile, self.user_profile.record_locator), self.user_profile.pk)
        self.assertEqual(locator_id(Account, self.account.record_locator), self.account.pk)
        self.assertIsNone(locator_id(UserProfile, None))
        self.assertIsNone(locator_id(UserProfile, ""))
        self.assertIsNone(locator_id(UserProfile, "userprofile-not-a-hashed-id"))

    def test_resolve_users(self):
        """Each locator's user; a deleted user, or no locator, has no id and no name."""
        deleted_locator = UserProfile(id=self.missing_id(UserProfile)).record_locator
        locators = [self.non_admin_user_profile.record_locator, deleted_locator, None]
        resolved = resolve_users(locators)
        self.assertEqual(
            resolved[self.non_admin_user_profile.record_locator],
            ResolvedUser(
                user_profile_id=self.non_admin_user_profile.pk,
                username=self.non_admin_user.username,
                user_id=self.non_admin_user.pk,
            ),
        )
        self.assertEqual(resolved[deleted_locator], ResolvedUser(user_profile_id=None, username=""))
        self.assertEqual(resolved[None], ResolvedUser(user_profile_id=None, username=""))

    def test_resolve_accounts(self):
        """Each locator's account; a deleted account, or no locator, has no id and no names."""
        deleted_locator = Account(id=self.missing_id(Account)).record_locator
        locators = [self.other_account.record_locator, deleted_locator, None]
        resolved = resolve_accounts(locators)
        self.assertEqual(
            resolved[self.other_account.record_locator],
            ResolvedAccount(
                account_id=self.other_account.pk,
                account_number=self.other_account.account_number or "",
                name=self.other_account.company_name or "",
            ),
        )
        self.assertEqual(resolved[deleted_locator], ResolvedAccount(account_id=None, account_number="", name=""))
        self.assertEqual(resolved[None], ResolvedAccount(account_id=None, account_number="", name=""))

    def test_resolve_api_keys(self):
        """Each locator's key; a deleted key keeps its id, without a name; no locator has neither."""
        deleted_key_id = str(uuid.uuid4())
        deleted_locator = api_key_locator(deleted_key_id)
        locators = [self.api_key.record_locator, deleted_locator, None]
        resolved = resolve_api_keys(locators)
        self.assertEqual(
            resolved[self.api_key.record_locator],
            ResolvedApiKey(key_id=str(self.api_key.key_id), name=self.api_key.name),
        )
        self.assertEqual(resolved[deleted_locator], ResolvedApiKey(key_id=deleted_key_id, name=""))
        self.assertEqual(resolved[None], ResolvedApiKey(key_id=None, name=""))

    def test_api_key_id_and_locator(self):
        """A key's locator and its key id lead to each other; a key id must be a UUID."""
        key_id = str(self.api_key.key_id)
        self.assertEqual(api_key_locator(key_id), self.api_key.record_locator)
        self.assertEqual(api_key_locator(key_id.upper()), self.api_key.record_locator)
        self.assertEqual(api_key_id(self.api_key.record_locator), key_id)
        self.assertIsNone(api_key_id(None))
        self.assertIsNone(api_key_id(""))
        with self.assertRaises(ValueError):
            api_key_locator("not-a-uuid")

    def missing_id(self, model_class) -> int:
        """Return an id that no row of a model has."""
        last_id = model_class.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
        retval = last_id + 100000
        return retval
