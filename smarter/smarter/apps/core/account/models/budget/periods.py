"""
Billing periods: the hour, day, week or month in which a budget's limit applies, and where each one begins and ends.

A budget of $10 per month has to know when a month begins. The periods follow the calendar of the platform's time zone,
so everybody's monthly allowance is renewed at the same moment, on the 1st.

- :class:`BudgetPeriod` lists the periods, and :data:`BUDGET_PERIOD_ADJECTIVES` has the words for a message.
- :func:`period_start` returns the beginning of the period that contains a time.
- :func:`add_periods` counts periods forward or back, for the end of a period and of a budget's duration.
"""

from calendar import monthrange
from datetime import datetime, timedelta

from django.db import models
from django.utils import timezone

from smarter.common.exceptions import SmarterValueError


class BudgetPeriod(models.TextChoices):
    """
    The length of a budget's billing period: an hour, a day, a week or a month.

    An operator chooses one as the ``period`` of a budget. The budget's periodic limit applies to the spending in each
    period, and its duration is a number of these periods.

    Periods follow the calendar of the platform's time zone, not the date on which the budget was attached. A day begins
    at midnight, a week on Monday, and a month on the 1st. A monthly budget that is attached on the 31st therefore
    starts again the next day.
    """

    HOUR = "hour", "Hour"
    DAY = "day", "Day"
    WEEK = "week", "Week"
    MONTH = "month", "Month"


BUDGET_PERIOD_ADJECTIVES: dict[str, str] = {
    BudgetPeriod.HOUR: "hourly",
    BudgetPeriod.DAY: "daily",
    BudgetPeriod.WEEK: "weekly",
    BudgetPeriod.MONTH: "monthly",
}
"""Each :class:`BudgetPeriod` as an adjective, for the reason that a lock gives, e.g. "the daily limit of $10.00"."""


def period_start(period: str, when: datetime) -> datetime:
    """
    Return the beginning of the billing period that contains a time.

    Periods follow the calendar of ``settings.TIME_ZONE``. A week begins on Monday.

    :param period: A :class:`BudgetPeriod`: hour, day, week or month.
    :param when: A time in the period.
    :returns: The beginning of the period.
    :raises SmarterValueError: If the period is unknown.
    """
    when = timezone.localtime(when).replace(minute=0, second=0, microsecond=0)
    if period == BudgetPeriod.HOUR:
        return when
    when = when.replace(hour=0)
    if period == BudgetPeriod.DAY:
        return when
    if period == BudgetPeriod.WEEK:
        return when - timedelta(days=when.weekday())
    if period == BudgetPeriod.MONTH:
        return when.replace(day=1)
    raise SmarterValueError(f"Unknown budget period: {period}")


def add_periods(period: str, start: datetime, periods: int) -> datetime:
    """
    Return the time that is a number of billing periods after another.

    A month keeps the day of ``start``, or the last day of a month that is too short to have it.

    :param period: A :class:`BudgetPeriod`: hour, day, week or month.
    :param start: The time to count from, usually the beginning of a period.
    :param periods: The number of periods to add. A negative number goes back.
    :returns: The later time.
    :raises SmarterValueError: If the period is unknown.
    """
    if period == BudgetPeriod.HOUR:
        return start + timedelta(hours=periods)
    if period == BudgetPeriod.DAY:
        return start + timedelta(days=periods)
    if period == BudgetPeriod.WEEK:
        return start + timedelta(weeks=periods)
    if period == BudgetPeriod.MONTH:
        months = start.year * 12 + start.month - 1 + periods
        year, month = divmod(months, 12)
        return start.replace(year=year, month=month + 1, day=min(start.day, monthrange(year, month + 1)[1]))
    raise SmarterValueError(f"Unknown budget period: {period}")


__all__ = [
    "BUDGET_PERIOD_ADJECTIVES",
    "BudgetPeriod",
    "add_periods",
    "period_start",
]
