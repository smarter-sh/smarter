"""Test :mod:`smarter.apps.backoffice.provider.billing.base`: what every provider billing reader shares."""

from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderBilledApiKey,
)
from smarter.apps.backoffice.provider.billing.base import (
    BilledUsage,
    CostTally,
    key_matches_hint,
    range_end,
    range_start,
    sorted_by_tokens,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


def billed_key(key_id: str, input_tokens: int, output_tokens: int) -> ProviderBilledApiKey:
    """A provider's key with some usage."""
    retval = ProviderBilledApiKey(
        key_id=key_id,
        name="",
        hint="",
        project_id="",
        requests=0,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        is_platform_key=False,
    )
    return retval


class TestBillingBase(SmarterTestBase):
    """The cost tally, the range's bounds, recognizing the platform's key, and sorting keys."""

    def test_cost_tally(self):
        """Costs add up by day, oldest first, and by line item and project, costliest first."""
        tally = CostTally()
        tally.add(date(2026, 11, 2), Decimal("0.70"), "gpt-6-luna, input", "proj_b")
        tally.add(date(2026, 11, 1), Decimal("0.25"), "gpt-6-luna, input", "proj_a")
        tally.add(date(2026, 11, 1), Decimal("0.05"), "gpt-6-luna, output", "")
        self.assertEqual(tally.total, Decimal("1.00"))
        days = [(day.day, day.cost) for day in tally.days()]
        self.assertEqual(days, [(date(2026, 11, 1), 0.30), (date(2026, 11, 2), 0.70)])
        line_items = [(item.name, item.cost) for item in tally.line_items()]
        self.assertEqual(line_items, [("gpt-6-luna, input", 0.95), ("gpt-6-luna, output", 0.05)])
        projects = [(project.project_id, project.cost) for project in tally.projects()]
        self.assertEqual(projects, [("proj_b", 0.70), ("proj_a", 0.25), ("", 0.05)])

    def test_an_empty_tally(self):
        tally = CostTally()
        self.assertEqual(tally.total, Decimal("0"))
        self.assertEqual(tally.days(), [])
        self.assertEqual(tally.line_items(), [])
        self.assertEqual(tally.projects(), [])

    def test_range_bounds(self):
        """A range covers its first day's first moment, up to the first moment after its last day, in UTC."""
        self.assertEqual(range_start(date(2026, 11, 1)), datetime(2026, 11, 1, tzinfo=dt_timezone.utc))
        self.assertEqual(range_end(date(2026, 11, 30)), datetime(2026, 12, 1, tzinfo=dt_timezone.utc))
        self.assertEqual(range_end(date(2026, 12, 31)), datetime(2027, 1, 1, tzinfo=dt_timezone.utc))

    def test_key_matches_hint(self):
        """A key matches a hint that shows its start and end."""
        key = "sk-proj-abc-platform-wxyz"
        self.assertTrue(key_matches_hint(key, "sk-proj-abc...wxyz"))
        self.assertFalse(key_matches_hint(key, "sk-proj-xyz...wxyz"))
        self.assertFalse(key_matches_hint(key, "sk-proj-abc...abcd"))
        self.assertFalse(key_matches_hint(None, "sk-proj-abc...wxyz"))
        self.assertFalse(key_matches_hint("", "sk-proj-abc...wxyz"))
        self.assertFalse(key_matches_hint(key, ""))
        self.assertFalse(key_matches_hint(key, "sk-proj-abc"))
        self.assertFalse(key_matches_hint(key, "...wxyz"))
        self.assertFalse(key_matches_hint(key, "sk-proj-abc..."))

    def test_key_matches_an_asterisk_hint(self):
        """OpenAI hides a key's middle with asterisks, e.g. sk-proj-****wxyz, with or without dots too."""
        key = "sk-proj-abc-platform-wxyz"
        self.assertTrue(key_matches_hint(key, "sk-proj-****************wxyz"))
        self.assertTrue(key_matches_hint(key, "sk-proj-****...****wxyz"))
        self.assertFalse(key_matches_hint(key, "sk-proj-****************abcd"))
        self.assertFalse(key_matches_hint(key, "sk-svcacct-****wxyz"))
        self.assertFalse(key_matches_hint(key, "sk-proj-****"))

    def test_sorted_by_tokens(self):
        """The keys with the most input and output tokens first."""
        keys = [billed_key("a", 10, 0), billed_key("b", 5, 50), billed_key("c", 20, 0)]
        self.assertEqual([api_key.key_id for api_key in sorted_by_tokens(keys)], ["b", "c", "a"])

    def test_billed_usage_defaults(self):
        """A reader's usage is fetched now, and is empty by default."""
        before = datetime.now(dt_timezone.utc)
        billed = BilledUsage()
        self.assertGreaterEqual(billed.fetched_at, before)
        self.assertEqual(billed.billed_cost, Decimal("0"))
        self.assertEqual(billed.api_keys, [])
