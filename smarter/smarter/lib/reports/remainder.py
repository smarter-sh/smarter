"""
The part of a usage report's totals that a breakdown's rows don't account for, so that every breakdown foots.

A usage report's totals can count more than its breakdowns can name. A superuser's whole report counts every charge,
from the hourly aggregated charges that budgets read, including the calls whose charges were deleted once they were
aggregated, and those of requests that weren't journaled: nothing says which user, key, account, model or source
made them. Each breakdown then adds one row for that difference, named :data:`UNATTRIBUTED`, so that its rows add up
to the report's totals, and the web console can check that they do.

The resource reports (:mod:`smarter.apps.core.account.reports.engine.usage`), a Provider's (:mod:`smarter.apps.backoffice.provider.reports.usage`)
and a Proxy's (:mod:`smarter.apps.backoffice.proxy.reports.usage`) use these helpers, each with the fields of its own totals.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Optional, TypeVar

from smarter.lib.typing import SmarterDictType

Row = TypeVar("Row")

UNATTRIBUTED = "(not attributed)"
"""The name of a breakdown's row for the usage that it can't name: see :func:`remainder_of`."""

COST_FIELD = "cost"
"""The field of a total that is an amount, in USD, rounded to 8 places."""

COST_PLACES = 8
"""The decimal places of a cost's remainder, so that a float's rounding error doesn't count as usage."""


def field_value(row: object, name: str) -> float:
    """
    A field of a total, a breakdown's row, or a mapping of either.

    :param row: A Pydantic model, or a mapping, e.g. ``model_dump()``'s.
    :param name: The field's name, in snake case.
    :returns: Its value, or 0 if it has none.
    """
    if isinstance(row, Mapping):
        value = row.get(name, 0)
    else:
        value = getattr(row, name, 0)
    return value or 0


def remainder_of(totals: object, rows: Iterable[object], fields: Sequence[str]) -> SmarterDictType:
    """
    The part of a report's totals that a breakdown's rows don't account for, field by field.

    :param totals: The report's totals.
    :param rows: The breakdown's rows.
    :param fields: The fields that the rows add up to the totals, e.g. the calls, tokens and cost of a breakdown by
        model, whose rows share their requests.
    :returns: The totals less the rows' sums, for each field, never below zero. A cost is rounded to
        :data:`COST_PLACES`.
    """
    accounted: dict[str, float] = {name: 0 for name in fields}
    for row in rows:
        for name in fields:
            accounted[name] += field_value(row, name)
    retval: SmarterDictType = {}
    for name in fields:
        difference = field_value(totals, name) - accounted[name]
        if name == COST_FIELD:
            retval[name] = max(round(difference, COST_PLACES), 0.0)
        else:
            retval[name] = max(int(difference), 0)
    return retval


def has_usage(remainder: Mapping[str, object]) -> bool:
    """
    Whether a remainder has any usage, so that its breakdown needs a row for it.

    :param remainder: A :func:`remainder_of`.
    :returns: True if any of its fields isn't zero.
    """
    for value in remainder.values():
        if value:
            return True
    return False


def with_unattributed(
    attributed: list[Row],
    unattributed: Mapping[str, object],
    totals: Optional[object],
    fields: Sequence[str],
    make_row: Callable[[SmarterDictType], Row],
) -> list[Row]:
    """
    A breakdown's named rows, and one :data:`UNATTRIBUTED` row for the usage that it can't name, if there is any.

    The usage that a breakdown can't name is the usage it found without a name, e.g. the requests without an API key,
    and, when the report's totals count more than the breakdown could find, the rest of them. With the totals, it is
    their :func:`remainder_of` the named rows, which includes the first; without them, it is the first alone.

    :param attributed: The breakdown's named rows.
    :param unattributed: The usage that the breakdown found without a name: its fields, or an empty mapping.
    :param totals: The report's totals; None when the breakdown isn't meant to add up to them, e.g. the keys of a
        report filtered by one key.
    :param fields: The fields that the rows add up to the totals. The fields of ``unattributed`` that aren't among
        them are kept as they are.
    :param make_row: Makes the breakdown's unattributed row of its fields.
    :returns: ``attributed``, with the unattributed row appended when it has usage. The caller sorts them.
    """
    values: SmarterDictType = dict(unattributed)
    if totals is not None:
        values.update(remainder_of(totals, attributed, fields))
    if has_usage(values):
        attributed.append(make_row(values))
    return attributed


__all__ = ["COST_FIELD", "COST_PLACES", "UNATTRIBUTED", "field_value", "has_usage", "remainder_of", "with_unattributed"]
