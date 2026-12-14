"""
A test assertion that a usage report's breakdown foots: its rows add up to the report's totals.

The resource reports', a Provider's and a Proxy's tests use it, each with the fields that its breakdowns add up in.
"""

from collections.abc import Iterable, Sequence
from unittest import TestCase

from smarter.lib.reports.remainder import COST_FIELD, field_value

COST_DELTA = 0.000001
"""How far a breakdown's cost may be from the totals', for a float's rounding error."""


def assert_foots(test: TestCase, rows: Iterable[object], totals: object, fields: Sequence[str], label: str) -> None:
    """
    Assert that a breakdown's rows add up to a report's totals, field by field.

    :param test: The test case that asserts.
    :param rows: The breakdown's rows.
    :param totals: The report's totals.
    :param fields: The fields that the rows add up in.
    :param label: The breakdown's name, for the failure's message.
    """
    rows = list(rows)
    for name in fields:
        rows_sum = sum(field_value(row, name) for row in rows)
        expected = field_value(totals, name)
        message = f"{label}: the rows' {name} add up to {rows_sum}, but the total is {expected}"
        if name == COST_FIELD:
            test.assertAlmostEqual(rows_sum, expected, delta=COST_DELTA, msg=message)
        else:
            test.assertEqual(rows_sum, expected, message)


__all__ = ["COST_DELTA", "assert_foots"]
