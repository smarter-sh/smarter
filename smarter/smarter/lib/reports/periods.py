"""
The periods of a usage report: days, weeks, months or years, in UTC, the platform's time zone.

A week starts on Monday. A report that names no start covers the last :data:`DEFAULT_PERIODS` periods up to its
end, and no report may have more than :data:`MAX_PERIODS` periods.
"""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.utils import timezone

from smarter.lib.reports.contract import Granularity

DEFAULT_PERIODS: dict[str, int] = {"day": 30, "week": 12, "month": 12, "year": 5}
"""How many periods a report covers when it names no start."""

MAX_PERIODS = 400
"""The most periods that one report may have, e.g. a little more than a year of days."""

TRUNCATE = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth, "year": TruncYear}
"""The database function that truncates a time to the start of its period."""


class UsageQueryError(ValueError):
    """A report that can't be made, e.g. a range that ends before it starts.

    Its message says why.
    """


def period_start(granularity: Granularity, day: date) -> date:
    """
    The first day of the period that contains a day.

    :param granularity: The length of the periods.
    :param day: The day.
    :returns: The day itself, the Monday of its week, the first of its month, or the first of its year.
    """
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    if granularity == "month":
        return day.replace(day=1)
    if granularity == "year":
        return day.replace(month=1, day=1)
    return day


def next_period_start(granularity: Granularity, start: date) -> date:
    """
    The first day of the period after the one that starts on a day.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the next period.
    """
    if granularity == "week":
        return start + timedelta(days=7)
    if granularity == "month":
        if start.month == 12:
            return date(start.year + 1, 1, 1)
        return date(start.year, start.month + 1, 1)
    if granularity == "year":
        return date(start.year + 1, 1, 1)
    return start + timedelta(days=1)


def previous_period_start(granularity: Granularity, start: date) -> date:
    """
    The first day of the period before the one that starts on a day.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the previous period.
    """
    if granularity == "week":
        return start - timedelta(days=7)
    if granularity == "month":
        if start.month == 1:
            return date(start.year - 1, 12, 1)
        return date(start.year, start.month - 1, 1)
    if granularity == "year":
        return date(start.year - 1, 1, 1)
    return start - timedelta(days=1)


def period_starts(granularity: Granularity, start: date, end: date) -> list[date]:
    """
    The first day of each period that a range touches, oldest first.

    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The periods' first days.
    :raises UsageQueryError: if the range has more than :data:`MAX_PERIODS` periods.
    """
    retval: list[date] = []
    current = period_start(granularity, start)
    while current <= end:
        retval.append(current)
        if len(retval) > MAX_PERIODS:
            raise UsageQueryError(
                f"The range has more than {MAX_PERIODS} periods. Choose a shorter range, or longer periods."
            )
        current = next_period_start(granularity, current)
    return retval


def report_range(
    granularity: Granularity, start: Optional[date], end: Optional[date], today: date
) -> tuple[date, date]:
    """
    The range of days that a report covers: the one asked for, else the last :data:`DEFAULT_PERIODS` periods to today.

    :param granularity: The length of the periods.
    :param start: The range's first day, or None for the default.
    :param end: The range's last day, or None for today.
    :param today: Today, in UTC.
    :returns: The range's first and last days.
    :raises UsageQueryError: if the range ends before it starts.
    """
    last_day = end or today
    first_day = start
    if first_day is None:
        first_day = period_start(granularity, last_day)
        for _ in range(DEFAULT_PERIODS[granularity] - 1):
            first_day = previous_period_start(granularity, first_day)
    if last_day < first_day:
        raise UsageQueryError("The range ends before it starts.")
    return first_day, last_day


def today_utc() -> date:
    """Today, in UTC."""
    now = timezone.now().astimezone(dt_timezone.utc)
    retval = now.date()
    return retval


def range_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """
    The times that a range of days covers: from the start of its first day, up to the start of the day after its last.

    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The first time, inclusive, and the time after the last, exclusive, in UTC.
    """
    first_time = datetime.combine(start, time.min, tzinfo=dt_timezone.utc)
    after_last_time = datetime.combine(end + timedelta(days=1), time.min, tzinfo=dt_timezone.utc)
    return first_time, after_last_time


def as_date(value: date | datetime) -> date:
    """A truncated time, as its day in UTC.

    A database may return a datetime or a date.
    """
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = value.astimezone(dt_timezone.utc)
        return value.date()
    return value


__all__ = [
    "DEFAULT_PERIODS",
    "MAX_PERIODS",
    "TRUNCATE",
    "Granularity",
    "UsageQueryError",
    "as_date",
    "next_period_start",
    "period_start",
    "period_starts",
    "previous_period_start",
    "range_bounds",
    "report_range",
    "today_utc",
]
