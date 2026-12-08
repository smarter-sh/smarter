# pylint: disable=wrong-import-position
"""Test Charge model."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from smarter.apps.account.models import AggregatedCharges, Charge, ChargeTypes
from smarter.apps.account.models.charge import get_daily_actuals
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.provider.models import Provider

# our stuff
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class TestCharge(TestAccountMixin):
    """Test Charge model."""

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
        """Test that we can do all crud operations."""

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
    """Test get_daily_actuals(): several resources' spending by day, aggregated or not."""

    def test_open_and_aggregated_charges_by_day(self):
        """A day's actuals add its open charges and its aggregated hours; other resources are apart."""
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
