"""
What the readers of the vendors' billing share: their result, their error, and helpers for dates and keys.

A reader calls a provider's own organization usage and cost api with an admin API key, and returns a
:class:`BilledUsage`. See :mod:`smarter.apps.backoffice.provider.billing.openai_costs` and
:mod:`smarter.apps.backoffice.provider.billing.anthropic_costs`.
"""

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ProviderBilledApiKey,
    ProviderBilledDay,
    ProviderBilledLineItem,
    ProviderBilledProject,
)

TIMEOUT = 30
"""Seconds to wait for each response of a provider's billing api."""

MAX_PAGES = 50
"""The most pages of one listing that a reader follows, so that a provider's endless cursor can't keep it busy."""

HINT_SEPARATOR = "..."
"""Separates the visible start and end of a provider's redacted key, e.g. ``sk-abc...wxyz``."""

HINT_PATTERN = re.compile(r"^(.+?)(?:\.\.\.|\*+)(.+)$")
"""A provider's redacted key: its visible start, then ``...`` or a run of asterisks, then its visible end.

Anthropic writes ``sk-ant-api03-R2D...igAA``, OpenAI ``sk-proj-****...****RNsA``.
"""


class ProviderBillingError(Exception):
    """A provider's billing api refused or failed.

    The message says why, and never holds a key.
    """


class BilledUsage(BaseModel):
    """
    What a provider billed over a range of days, as one of the billing readers returns it.

    ``billed_cost`` is the total, in USD. The lists break it down by day, by line item and by project, and ``api_keys``
    holds the tokens that each API key used. ``fetched_at`` is when the provider was asked, since the result is cached.
    """

    fetched_at: datetime = Field(default_factory=lambda: datetime.now(dt_timezone.utc))
    billed_cost: Decimal = Decimal("0")
    days: list[ProviderBilledDay] = Field(default_factory=list)
    line_items: list[ProviderBilledLineItem] = Field(default_factory=list)
    projects: list[ProviderBilledProject] = Field(default_factory=list)
    api_keys: list[ProviderBilledApiKey] = Field(default_factory=list)


class CostTally:
    """
    Adds up a provider's costs by day, line item and project, for a :class:`BilledUsage`.

    A reader calls :meth:`add` for each result of the provider's cost api, then reads ``total``, :meth:`days`,
    :meth:`line_items` and :meth:`projects`. Costs are added as ``Decimal``, so that no cent is lost to rounding, and
    converted to ``float`` only when they are read.
    """

    def __init__(self) -> None:
        """Initialize every total to zero."""
        self.total = Decimal("0")
        self.by_day: dict[date, Decimal] = defaultdict(Decimal)
        self.by_line_item: dict[str, Decimal] = defaultdict(Decimal)
        self.by_project: dict[str, Decimal] = defaultdict(Decimal)

    def add(self, day: date, amount: Decimal, line_item: str, project_id: str) -> None:
        """
        Add one result.

        :param day: The day it was billed.
        :param amount: Its cost, in USD.
        :param line_item: The provider's name for its line, or empty.
        :param project_id: Its project or workspace, or empty.
        """
        self.total += amount
        self.by_day[day] += amount
        self.by_line_item[line_item] += amount
        self.by_project[project_id] += amount

    def days(self) -> list[ProviderBilledDay]:
        """
        Return the cost of each day, the oldest first.

        :returns: One row for each day that has a cost.
        """
        retval: list[ProviderBilledDay] = []
        for day in sorted(self.by_day):
            cost = float(self.by_day[day])
            retval.append(ProviderBilledDay(day=day, cost=cost))
        return retval

    def line_items(self) -> list[ProviderBilledLineItem]:
        """
        Return the cost of each line item, the most expensive first.

        :returns: One row for each line item.
        """
        retval: list[ProviderBilledLineItem] = []
        for name, amount in sorted(self.by_line_item.items(), key=lambda item: -item[1]):
            retval.append(ProviderBilledLineItem(name=name, cost=float(amount)))
        return retval

    def projects(self) -> list[ProviderBilledProject]:
        """
        Return the cost of each project, the most expensive first.

        :returns: One row for each project or workspace.
        """
        retval: list[ProviderBilledProject] = []
        for project_id, amount in sorted(self.by_project.items(), key=lambda item: -item[1]):
            retval.append(ProviderBilledProject(project_id=project_id, cost=float(amount)))
        return retval


def range_start(start: date) -> datetime:
    """
    Return the first moment of a range of days, in UTC.

    :param start: The range's first day.
    :returns: Midnight at the start of that day.
    """
    retval = datetime.combine(start, time.min, tzinfo=dt_timezone.utc)
    return retval


def range_end(end: date) -> datetime:
    """
    Return the end of a range of days, in UTC, which the range itself doesn't include.

    :param end: The range's last day.
    :returns: Midnight at the start of the following day.
    """
    after_last_day = end + timedelta(days=1)
    retval = datetime.combine(after_last_day, time.min, tzinfo=dt_timezone.utc)
    return retval


def key_matches_hint(key: Optional[str], hint: str) -> bool:
    """
    Whether a key is the one that a provider's redacted form of it shows, e.g. ``sk-abc...wxyz``.

    :param key: The key, or None.
    :param hint: The provider's redacted form: the key's start and end, as :data:`HINT_PATTERN` reads it.
    :returns: True if the key starts and ends as the hint does.
    """
    if not key:
        return False
    match = HINT_PATTERN.match(hint)
    if match is None:
        return False
    prefix = match.group(1)
    # the rest of a mixed mask, e.g. the "...****" of "sk-proj-****...****wxyz", is not part of the key's end.
    suffix = match.group(2).lstrip("*.")
    if not suffix:
        return False
    retval = key.startswith(prefix) and key.endswith(suffix)
    return retval


def sorted_by_tokens(api_keys: list[ProviderBilledApiKey]) -> list[ProviderBilledApiKey]:
    """
    Return API keys sorted by the tokens that they used, input and output together, the most first.

    :param api_keys: The API keys.
    :returns: A new, sorted list.
    """
    retval = sorted(api_keys, key=lambda api_key: -(api_key.input_tokens + api_key.output_tokens))
    return retval


__all__ = [
    "BilledUsage",
    "CostTally",
    "ProviderBillingError",
    "key_matches_hint",
    "range_end",
    "range_start",
    "sorted_by_tokens",
]
