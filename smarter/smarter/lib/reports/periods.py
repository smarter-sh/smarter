"""
Divide the date range of a usage report into days, weeks, months or years.

All dates are in UTC. Weeks begin on Monday. Without a start date, a report includes the most recent
:data:`DEFAULT_PERIODS`. A report can have at most :data:`MAX_PERIODS`.
"""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.utils import timezone

from .contract import Granularity

DEFAULT_PERIODS: dict[str, int] = {"day": 30, "week": 12, "month": 12, "year": 5}
"""The number of periods in a report without a start date, by granularity."""

MAX_PERIODS = 400
"""The maximum number of periods in a report."""

TRUNCATE = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth, "year": TruncYear}
"""The database function that truncates a timestamp to the start of its period, by granularity."""


class UsageQueryError(ValueError):
    """
    Raised if the parameters of a report are invalid, e.g. if the range ends before it starts.

    The message is intended for the user, and explains how to correct the parameters.
    """


def period_start(granularity: Granularity, day: date) -> date:
    """
    Return the first day of the period that contains a date.

    :param granularity: The length of the periods.
    :param day: The date.
    :returns: The first day of the period.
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
    Return the first day of the following period.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the following period.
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
    Return the first day of the preceding period.

    :param granularity: The length of the periods.
    :param start: The first day of a period.
    :returns: The first day of the preceding period.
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
    Return the first day of each period in a date range, in ascending order.

    :param granularity: The length of the periods.
    :param start: The first day of the range.
    :param end: The last day of the range.
    :returns: The first days of the periods. The first period can begin before ``start``.
    :raises UsageQueryError: If the range has more than :data:`MAX_PERIODS`.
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
    Return the date range of a report, applying the defaults for missing dates.

    :param granularity: The length of the periods.
    :param start: The first day, or None for a range of :data:`DEFAULT_PERIODS`.
    :param end: The last day, or None for today.
    :param today: The current date in UTC.
    :returns: A tuple of the first and last day.
    :raises UsageQueryError: If the range ends before it starts.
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
    """
    Return the current date in UTC, which can differ from the date in the user's time zone.

    :returns: The date.
    """
    now = timezone.now().astimezone(dt_timezone.utc)
    retval = now.date()
    return retval


def range_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """
    Return the timestamps that delimit a date range.

    :param start: The first day of the range.
    :param end: The last day of the range.
    :returns: A tuple of the start of the first day, inclusive, and the start of the day after the last one, exclusive,
        in UTC.
    """
    first_time = datetime.combine(start, time.min, tzinfo=dt_timezone.utc)
    after_last_time = datetime.combine(end + timedelta(days=1), time.min, tzinfo=dt_timezone.utc)
    return first_time, after_last_time


def as_date(value: date | datetime) -> date:
    """
    Convert the result of a :data:`TRUNCATE` function to a date in UTC.

    :param value: The result, which is a date or a datetime, depending on the database.
    :returns: The date.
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
