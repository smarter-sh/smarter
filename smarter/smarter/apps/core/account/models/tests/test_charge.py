# pylint: disable=wrong-import-position
"""Test the Charge model, the totals that are read from charges, and their aggregation."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.account.models import AggregatedCharges, Charge, ChargeTypes
from smarter.apps.core.account.models.charge import (
    aggregate_charges,
    get_actuals,
    get_daily_actuals,
    get_last_charged,
    get_lifetime_actuals,
)
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.context import new_journal_key

# our stuff
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestCharge(TestAccountMixin):
    """
    Test creating, reading, changing and deleting a Charge.

    The charge is for a Provider that the class creates, whose record locator it stores.
    """

    provider: Provider

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = Provider.objects.create(name="Test Provider", user_profile=cls.user_profile)
        logger.debug("Created provider: %s", cls.provider)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.provider.delete()
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("Error deleting provider: %s", e)

        super().tearDownClass()
        logger.debug("Tear down complete.")

    def test_crud(self):
        """A charge is created, changed and deleted, and has the values that it was last saved with."""

        resource_locator = self.provider.record_locator
        charge = Charge.objects.create(
            resource_locator=resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=20,
            total_tokens=30,
        )
        self.addCleanup(Charge.objects.filter(resource_locator=resource_locator).delete)

        charge = Charge.objects.get(pk=charge.pk)
        self.assertEqual(charge.resource_locator, resource_locator)
        self.assertEqual(charge.charge_type, ChargeTypes.PROMPT_COMPLETION.value)
        self.assertEqual(charge.prompt_tokens, 10)
        self.assertEqual(charge.completion_tokens, 20)
        self.assertEqual(charge.total_tokens, 30)

        charge.charge_type = ChargeTypes.PLUGIN.value
        charge.prompt_tokens = 15
        charge.completion_tokens = 25
        charge.total_tokens = 40
        charge.save()

        charge = Charge.objects.get(pk=charge.pk)
        self.assertEqual(charge.charge_type, ChargeTypes.PLUGIN.value)
        self.assertEqual(charge.prompt_tokens, 15)
        self.assertEqual(charge.completion_tokens, 25)
        self.assertEqual(charge.total_tokens, 40)

        charge.delete()
        self.assertFalse(Charge.objects.filter(pk=charge.pk).exists())


class TestGetDailyActuals(TestAccountMixin):
    """
    Test get_daily_actuals(), which returns the spending of several resources by day.

    A day's total adds the charges that aren't aggregated yet to the aggregated hours of that day. The test creates one
    of each for a resource with a made-up record locator, and compares it with a resource without charges.
    """

    def test_open_and_aggregated_charges_by_day(self):
        """A day's actuals add its open charges and its aggregated hours, for each resource separately."""
        first = f"widget-{self.hash_suffix}a"
        second = f"widget-{self.hash_suffix}b"
        now = timezone.localtime(timezone.now())
        yesterday = now - timedelta(days=1)
        charge = Charge.objects.create(
            resource_locator=first,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=3,
            completion_tokens=2,
            total_tokens=5,
            total_cost=Decimal("0.10"),
        )
        self.addCleanup(charge.delete)
        aggregated = AggregatedCharges.objects.create(
            resource_locator=first,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=yesterday.year,
            month=yesterday.month,
            day=yesterday.day,
            hour=yesterday.hour,
            records=4,
            prompt_tokens=30,
            completion_tokens=10,
            total_tokens=40,
            total_cost=Decimal("1.00"),
        )
        self.addCleanup(aggregated.delete)
        start = (now - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
        actuals = get_daily_actuals([first, second], start)
        self.assertEqual(actuals[second], {})
        today_actuals = actuals[first][timezone.localdate(charge.created_at)]
        self.assertEqual((today_actuals.records, today_actuals.total_tokens), (1, 5))
        yesterday_actuals = actuals[first][yesterday.date()]
        self.assertEqual((yesterday_actuals.records, yesterday_actuals.total_cost), (4, Decimal("1.00")))
        self.assertEqual(get_daily_actuals([], start), {})


class TestGetLifetimeActuals(TestAccountMixin):
    """
    Test get_lifetime_actuals(), which returns the whole spending of several resources.

    A resource's total adds the charges that aren't aggregated yet to every aggregated row, whatever its age. The
    resources have made-up record locators.
    """

    def test_open_and_aggregated_charges(self):
        """A resource's actuals add its open charges and every aggregated hour, for each resource separately."""
        first = f"widget-{self.hash_suffix}c"
        second = f"widget-{self.hash_suffix}d"
        charge = Charge.objects.create(
            resource_locator=first,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=3,
            completion_tokens=2,
            total_tokens=5,
            total_cost=Decimal("0.10"),
        )
        self.addCleanup(charge.delete)
        aggregated = AggregatedCharges.objects.create(
            resource_locator=first,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=2019,
            month=3,
            day=1,
            hour=0,
            records=4,
            prompt_tokens=30,
            completion_tokens=10,
            total_tokens=40,
            total_cost=Decimal("1.00"),
        )
        self.addCleanup(aggregated.delete)
        actuals = get_lifetime_actuals([first, second])
        self.assertEqual(actuals[first].records, 5)
        self.assertEqual(actuals[first].prompt_tokens, 33)
        self.assertEqual(actuals[first].total_tokens, 45)
        self.assertEqual(actuals[first].total_cost, Decimal("1.10"))
        self.assertEqual(actuals[second].records, 0)
        self.assertEqual(get_lifetime_actuals([]), {})


class TestGetLastCharged(TestAccountMixin):
    """
    Test get_last_charged(), which returns when each of several resources was last charged.

    The time comes from the charges that aren't aggregated yet and from the aggregated hours, whichever is later. The
    resources have made-up record locators.
    """

    def test_open_and_aggregated_charges(self):
        """An open charge's time, or an aggregated hour's start, whichever is later; an uncharged resource is absent."""
        first = f"widget-{self.hash_suffix}e"
        second = f"widget-{self.hash_suffix}f"
        third = f"widget-{self.hash_suffix}g"
        charge = Charge.objects.create(
            resource_locator=first,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=3,
            completion_tokens=2,
            total_tokens=5,
        )
        self.addCleanup(charge.delete)
        for locator, year in ((first, 2019), (second, 2020)):
            aggregated = AggregatedCharges.objects.create(
                resource_locator=locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                year=year,
                month=3,
                day=1,
                hour=7,
                records=1,
                prompt_tokens=3,
                completion_tokens=2,
                total_tokens=5,
            )
            self.addCleanup(aggregated.delete)
        last = get_last_charged([first, second, third])
        charge.refresh_from_db()
        self.assertEqual(last[first], charge.created_at)
        expected = timezone.make_aware(datetime(2020, 3, 1, 7), timezone.get_default_timezone())
        self.assertEqual(last[second], expected)
        self.assertNotIn(third, last)
        self.assertEqual(get_last_charged([]), {})


class TestAggregateJournaledCharges(TestAccountMixin):
    """
    Test that aggregate_charges() keeps the charges of journaled requests, and deletes the others.

    A kept charge is marked as aggregated, so that the totals count it once, and a later run doesn't aggregate it again.
    The function aggregates every Charge in the database, so each test runs inside a transaction that is rolled back.
    :meth:`create_charges` charges a resource, with or without a journal key.
    """

    def create_charges(self, resource_locator: str, journal_key: Optional[str], count: int) -> None:
        """Charge a resource for ``count`` requests, as ``create_charge()`` does, with or without a journal key."""
        for _ in range(count):
            create_charge(
                resource_locator=resource_locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=3,
                completion_tokens=2,
                total_tokens=5,
                total_cost="0.10",
                model="gpt-4o",
                journal_key=journal_key,
            )

    def test_keeps_journaled_charges_and_deletes_the_others(self):
        """A journaled charge is kept and marked; an unjournaled one is deleted; both are aggregated, once."""
        resource_locator = self.user_profile.record_locator
        journal_key = new_journal_key()
        with transaction.atomic():
            try:
                self.create_charges(resource_locator, journal_key, 1)
                self.create_charges(resource_locator, None, 2)

                self.assertGreaterEqual(aggregate_charges(), 3)
                sums = {"records": 3, "tokens": 15}
                aggregated = AggregatedCharges.objects.filter(resource_locator=resource_locator)
                self.assertEqual(aggregated.aggregate(records=Sum("records"), tokens=Sum("total_tokens")), sums)
                remaining = Charge.objects.filter(resource_locator=resource_locator)
                self.assertEqual(list(remaining.values_list("journal_key", flat=True)), [journal_key])
                self.assertIsNotNone(remaining.get().aggregated_at)

                # a second run doesn't aggregate the kept charge again.
                aggregate_charges()
                aggregated = AggregatedCharges.objects.filter(resource_locator=resource_locator)
                self.assertEqual(aggregated.aggregate(records=Sum("records"), tokens=Sum("total_tokens")), sums)
                self.assertEqual(Charge.objects.filter(resource_locator=resource_locator).count(), 1)
            finally:
                transaction.set_rollback(True)

    def test_actuals_count_a_kept_charge_once(self):
        """``get_actuals()`` and ``get_daily_actuals()`` count a kept charge in its aggregate only."""
        resource_locator = self.user_profile.record_locator
        start = timezone.now() - timedelta(days=1)
        with transaction.atomic():
            try:
                self.create_charges(resource_locator, new_journal_key(), 2)
                self.create_charges(resource_locator, None, 1)
                before = get_actuals(resource_locator, start=start)
                self.assertEqual((before.records, before.total_tokens), (3, 15))

                aggregate_charges()
                # a new charge, not yet aggregated, is counted by itself.
                self.create_charges(resource_locator, new_journal_key(), 1)

                actuals = get_actuals(resource_locator, start=start)
                self.assertEqual((actuals.records, actuals.total_tokens), (4, 20))
                self.assertEqual(actuals.total_cost, Decimal("0.40"))
                daily = get_daily_actuals([resource_locator], start)[resource_locator]
                self.assertEqual(sum(day.records for day in daily.values()), 4)
                self.assertEqual(sum(day.total_tokens for day in daily.values()), 20)
                lifetime = get_lifetime_actuals([resource_locator])[resource_locator]
                self.assertEqual((lifetime.records, lifetime.total_tokens), (4, 20))
            finally:
                transaction.set_rollback(True)

    def test_past_months_are_rolled_up_into_their_own_days(self):
        """The hours of a past month become days of that month, with every call counted, however often it runs."""
        resource_locator = self.user_profile.record_locator
        fields = {
            "resource_locator": resource_locator,
            "charge_type": ChargeTypes.PROMPT_COMPLETION.value,
            "prompt_tokens": 3,
            "completion_tokens": 2,
            "total_tokens": 5,
            "total_cost": Decimal("0.10"),
        }
        this_month = timezone.localtime(timezone.now())
        with transaction.atomic():
            try:
                for day, hour, records in ((4, 9, 2), (4, 10, 3), (7, 0, 1), (7, 23, 4), (8, 0, 6)):
                    AggregatedCharges.objects.create(year=2025, month=3, day=day, hour=hour, records=records, **fields)
                AggregatedCharges.objects.create(
                    year=this_month.year, month=this_month.month, day=1, hour=5, records=1, **fields
                )
                aggregated = AggregatedCharges.objects.filter(resource_locator=resource_locator)
                columns = ("year", "month", "day", "hour", "records", "total_tokens", "total_cost")
                expected = [
                    (2025, 3, 4, 0, 5, 10, Decimal("0.20000")),
                    (2025, 3, 7, 0, 5, 10, Decimal("0.20000")),
                    (2025, 3, 8, 0, 6, 5, Decimal("0.10000")),
                    # this month keeps its hours.
                    (this_month.year, this_month.month, 1, 5, 1, 5, Decimal("0.10000")),
                ]
                # again, a month later: a rolled-up day was created after its own month, and keeps its day.
                for _ in range(2):
                    aggregate_charges()
                    rows = aggregated.order_by("year", "month", "day", "hour").values_list(*columns)
                    self.assertEqual(list(rows), expected)
                    aggregated.update(created_at=this_month - timedelta(days=31))
            finally:
                transaction.set_rollback(True)
