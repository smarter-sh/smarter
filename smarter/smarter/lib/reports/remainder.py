"""
Calculate the usage that the breakdowns of a report can't attribute.

The totals of a report can exceed the sum of a breakdown's rows. For example, the totals for a superuser include
aggregated charges, which don't identify the user, API key or model. In this case, the breakdown has an additional row,
:data:`UNATTRIBUTED`, for the difference, so that its rows add up to the totals.

The functions are used by the reports of resources (:mod:`smarter.apps.core.account.reports.engine.usage`), Providers
(:mod:`smarter.apps.backoffice.provider.reports.usage`) and Proxies
(:mod:`smarter.apps.backoffice.proxy.reports.usage`).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Optional, TypeVar

from smarter.lib.typing import SmarterDictType

Row = TypeVar("Row")

UNATTRIBUTED = "(not attributed)"
"""The name of the row for usage that a breakdown can't attribute."""

COST_FIELD = "cost"
"""The name of the field that contains the cost, in USD."""

COST_PLACES = 8
"""The number of decimal places to which a cost is rounded, so that floating-point errors aren't reported as usage."""


def field_value(row: object, name: str) -> float:
    """
    Return the value of a numeric field of a row or of the totals.

    :param row: A Pydantic model or a mapping.
    :param name: The name of the field, in snake case.
    :returns: The value, or 0 if it is missing or None.
    """
    if isinstance(row, Mapping):
        value = row.get(name, 0)
    else:
        value = getattr(row, name, 0)
    return value or 0


def remainder_of(totals: object, rows: Iterable[object], fields: Sequence[str]) -> SmarterDictType:
    """
    Return the difference between the totals of a report and the sum of a breakdown's rows.

    :param totals: The totals.
    :param rows: The rows of the breakdown.
    :param fields: The fields to calculate. Fields that don't add up must be omitted, e.g. the number of requests in the
        breakdown by model, because a request can use several models.
    :returns: The difference for each field, or 0 if it is negative.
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
    Return whether any field of a remainder is nonzero.

    :param remainder: The result of :func:`remainder_of`.
    :returns: True if the breakdown needs a row for the remainder.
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
    Append a row for unattributed usage to a breakdown, if there is any.

    :param attributed: The rows of the breakdown, to which the new row is appended.
    :param unattributed: The unattributed usage that the breakdown's query found, e.g. of requests without an API key.
    :param totals: The totals of the report, from which the unattributed usage is calculated with :func:`remainder_of`.
        None if the breakdown isn't supposed to add up to the totals, e.g. because of a filter; in that case, only
        ``unattributed`` is used.
    :param fields: The fields that add up to the totals. Other fields retain their values from ``unattributed``.
    :param make_row: A function that creates a row from its fields.
    :returns: ``attributed``. The rows aren't sorted.
    """
    values: SmarterDictType = dict(unattributed)
    if totals is not None:
        values.update(remainder_of(totals, attributed, fields))
    if has_usage(values):
        attributed.append(make_row(values))
    return attributed


__all__ = ["COST_FIELD", "COST_PLACES", "UNATTRIBUTED", "field_value", "has_usage", "remainder_of", "with_unattributed"]
