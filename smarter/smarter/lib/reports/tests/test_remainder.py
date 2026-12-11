"""Test :mod:`smarter.lib.reports.remainder`: the unattributed row that makes a breakdown foot."""

from pydantic import BaseModel

from smarter.lib.reports.remainder import (
    UNATTRIBUTED,
    field_value,
    has_usage,
    remainder_of,
    with_unattributed,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .footing import assert_foots

FIELDS = ("requests", "total_tokens", "cost")


class Row(BaseModel):
    """A breakdown's row, as the reports' contracts have them."""

    name: str = ""
    requests: int = 0
    total_tokens: int = 0
    cost: float = 0.0


class TestRemainder(SmarterTestBase):
    """The remainder of a report's totals, and the breakdown's row for it."""

    def test_field_value_of_a_model_and_a_mapping(self):
        self.assertEqual(field_value(Row(requests=2), "requests"), 2)
        self.assertEqual(field_value({"requests": 3}, "requests"), 3)
        self.assertEqual(field_value({"requests": None}, "requests"), 0)
        self.assertEqual(field_value(Row(), "missing"), 0)

    def test_remainder_of_is_never_negative(self):
        """Rows that count more than the totals, e.g. after a backfill, leave no negative remainder."""
        totals = Row(requests=1, total_tokens=10, cost=0.5)
        rows = [{"requests": 3, "total_tokens": 4, "cost": 0.1}]
        remainder = remainder_of(totals, rows, FIELDS)
        self.assertEqual(remainder["requests"], 0)
        self.assertEqual(remainder["total_tokens"], 6)
        self.assertAlmostEqual(remainder["cost"], 0.4)

    def test_remainder_of_rounds_a_cost(self):
        """A float's rounding error isn't usage."""
        totals = Row(cost=0.3)
        rows = [Row(cost=0.1), Row(cost=0.2)]
        remainder = remainder_of(totals, rows, FIELDS)
        self.assertEqual(remainder["cost"], 0.0)
        self.assertFalse(has_usage(remainder))

    def test_with_unattributed_adds_the_remainder(self):
        """The unattributed row is what the named rows leave of the totals, the breakdown's own unnamed usage included."""
        totals = Row(requests=10, total_tokens=100, cost=1.0)
        rows = [Row(name="a", requests=4, total_tokens=40, cost=0.4)]
        unnamed = {"requests": 1, "total_tokens": 5, "cost": 0.05}
        retval = with_unattributed(rows, unnamed, totals, FIELDS, lambda values: Row(name=UNATTRIBUTED, **values))
        self.assertEqual([row.name for row in retval], ["a", UNATTRIBUTED])
        self.assertEqual(retval[1].requests, 6)
        assert_foots(self, retval, totals, FIELDS, "rows")

    def test_with_unattributed_keeps_the_other_fields(self):
        """A field that the rows don't add up in, e.g. a model's shared requests, is the breakdown's own."""
        totals = Row(requests=10, total_tokens=100, cost=1.0)
        rows = [Row(name="a", requests=10, total_tokens=40, cost=0.4)]
        unnamed = {"requests": 2}
        retval = with_unattributed(
            rows, unnamed, totals, ("total_tokens", "cost"), lambda values: Row(name=UNATTRIBUTED, **values)
        )
        self.assertEqual(retval[1].requests, 2)
        self.assertEqual(retval[1].total_tokens, 60)

    def test_without_totals(self):
        """Without the totals, the unattributed row is the breakdown's own unnamed usage, if there is any."""
        rows = [Row(name="a", requests=1)]
        retval = with_unattributed(rows, {"requests": 2}, None, FIELDS, lambda values: Row(name=UNATTRIBUTED, **values))
        self.assertEqual([(row.name, row.requests) for row in retval], [("a", 1), (UNATTRIBUTED, 2)])
        nothing = with_unattributed([Row(name="b")], {}, None, FIELDS, lambda values: Row(name=UNATTRIBUTED, **values))
        self.assertEqual([row.name for row in nothing], ["b"])

    def test_no_row_when_the_rows_foot(self):
        totals = Row(requests=1, total_tokens=10, cost=0.1)
        rows = [Row(name="a", requests=1, total_tokens=10, cost=0.1)]
        retval = with_unattributed(rows, {}, totals, FIELDS, lambda values: Row(name=UNATTRIBUTED, **values))
        self.assertEqual(len(retval), 1)

    def test_assert_foots_fails_on_rows_that_dont(self):
        with self.assertRaises(AssertionError):
            assert_foots(self, [Row(requests=1)], Row(requests=2), FIELDS, "rows")
        with self.assertRaises(AssertionError):
            assert_foots(self, [Row(cost=0.1)], Row(cost=0.2), FIELDS, "rows")
