"""
What every provider billing reader shares: the usage that it reads, its errors, and how it recognizes the platform's key.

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
    """What a provider billed over a range of days, as one of its billing readers read it."""

    fetched_at: datetime = Field(default_factory=lambda: datetime.now(dt_timezone.utc))
    billed_cost: Decimal = Decimal("0")
    days: list[ProviderBilledDay] = Field(default_factory=list)
    line_items: list[ProviderBilledLineItem] = Field(default_factory=list)
    projects: list[ProviderBilledProject] = Field(default_factory=list)
    api_keys: list[ProviderBilledApiKey] = Field(default_factory=list)


class CostTally:
    """Adds up a provider's cost results by day, line item and project, then makes a :class:`BilledUsage` of them."""

    def __init__(self) -> None:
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
        """The cost of each day, oldest first."""
        retval: list[ProviderBilledDay] = []
        for day in sorted(self.by_day):
            cost = float(self.by_day[day])
            retval.append(ProviderBilledDay(day=day, cost=cost))
        return retval

    def line_items(self) -> list[ProviderBilledLineItem]:
        """The cost of each line item, costliest first."""
        retval: list[ProviderBilledLineItem] = []
        for name, amount in sorted(self.by_line_item.items(), key=lambda item: -item[1]):
            retval.append(ProviderBilledLineItem(name=name, cost=float(amount)))
        return retval

    def projects(self) -> list[ProviderBilledProject]:
        """The cost of each project, costliest first."""
        retval: list[ProviderBilledProject] = []
        for project_id, amount in sorted(self.by_project.items(), key=lambda item: -item[1]):
            retval.append(ProviderBilledProject(project_id=project_id, cost=float(amount)))
        return retval


def range_start(start: date) -> datetime:
    """The first moment of a range's first day, in UTC."""
    retval = datetime.combine(start, time.min, tzinfo=dt_timezone.utc)
    return retval


def range_end(end: date) -> datetime:
    """The first moment of the day after a range's last day, in UTC: the range's exclusive end."""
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
    """The keys, the most tokens first."""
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
