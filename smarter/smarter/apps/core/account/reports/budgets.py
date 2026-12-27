"""
The budget history: which budgets were exceeded, and when.

A budget limits what a resource may spend in a billing period. To decide whether a limit is right, an administrator
needs to know how often the resource reached it. :func:`build_budget_history` returns one row for each budget that is
attached to a resource (:class:`~smarter.apps.core.account.models.ResourceConstraint`), with the resource's spending in
each of its most recent billing periods, and whether that spending reached the limit.

**How it works**

1. :func:`visible_attachments` finds the attached budgets that the user may see.
2. :func:`hourly_actuals` reads what each budget's resource spent, by hour.
3. :func:`history_periods` adds the hours up into billing periods, and compares each period with the budget's limit.
4. :func:`history_row` combines the periods with the budget's limits, its lock, and the resource's name.

**Limits**

- **The history is computed, not recorded.** Smarter stores neither a budget's past limits nor its past locks, only when
  it last warned and when a limit was last reached. The report therefore derives the history from the resource's
  charges, which are kept permanently (:func:`~smarter.apps.core.account.models.charge.get_hourly_actuals`), and
  compares every period with the current limit. If a limit was raised, an earlier period that exceeded the old limit may
  not be shown as exceeded.
- **An hourly budget's history starts this month**, because Smarter keeps the usage of earlier months by day.

:func:`~smarter.apps.core.account.models.budget.is_visible` decides who sees which budgets, as it does in the console's
list of budgets.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from django.utils import timezone

from smarter.apps.core.account.api.web.reports.contract import (
    BUDGET_HISTORY_PERIODS,
    BudgetHistoryPeriod,
    BudgetHistoryReport,
    BudgetHistoryRow,
    BudgetHistoryTotals,
)
from smarter.apps.core.account.models import Budget, ResourceConstraint, UserProfile
from smarter.apps.core.account.models.budget import (
    BudgetPeriod,
    ResourceLock,
    add_periods,
    is_visible,
    period_start,
)
from smarter.apps.core.account.models.charge import Actuals, get_hourly_actuals

from .charges import (
    API_KEY_PREFIX,
    USER_PREFIX,
    resolve_users,
)
from .engine.resources import kind_of, locator_models, resolve_resources
from .scope import usage_scope


def visible_attachments(user_profile: UserProfile) -> list[ResourceConstraint]:
    """
    Return the attached budgets that a user may see.

    :param user_profile: The signed-in user's profile.
    :returns: The attachments, with their budgets, in order of the budget's name and the resource's record locator.
    """
    constraints = ResourceConstraint.objects.filter(budget__isnull=False).select_related("budget")
    constraints = constraints.order_by("budget__name", "resource_locator")
    retval: list[ResourceConstraint] = []
    for constraint in constraints:
        if is_visible(user_profile, constraint.resource_locator):
            retval.append(constraint)
    return retval


def first_period(constraint: ResourceConstraint, now: datetime) -> datetime:
    """
    Return the start of the first billing period in an attached budget's history.

    :param constraint: The attached budget.
    :param now: The time of the report.
    :returns: The start of the oldest of the last
        :data:`~smarter.apps.core.account.api.web.reports.contract.BUDGET_HISTORY_PERIODS` periods, or of the period in
        which the budget took effect, if that is later. An hourly budget's history starts no earlier than the current
        month.
    """
    period: str = constraint.budget.period  # type: ignore[union-attr]
    current = period_start(period, now)
    retval = add_periods(period, current, 1 - BUDGET_HISTORY_PERIODS)
    retval = max(retval, period_start(period, constraint.start_date))
    if period == BudgetPeriod.HOUR:
        # the usage of a month before this one is kept by day, so its hours aren't known.
        this_month = period_start(BudgetPeriod.MONTH, now)
        retval = max(retval, this_month)
    # a budget may start in the future: its history is then the current period alone.
    return min(retval, current)


def hourly_actuals(constraints: list[ResourceConstraint], now: datetime) -> dict[int, dict[datetime, Actuals]]:
    """
    Return what the resource of each attached budget spent, by hour.

    The function runs two queries for each distinct billing period, such as ``month``, not for each budget.

    :param constraints: The attached budgets.
    :param now: The time of the report.
    :returns: The actuals of each budget's resource, by the hour in which they were spent. The outer key is the id of
        the :class:`~smarter.apps.core.account.models.ResourceConstraint`.
    """
    by_period: dict[str, list[ResourceConstraint]] = {}
    for constraint in constraints:
        period: str = constraint.budget.period  # type: ignore[union-attr]
        by_period.setdefault(period, []).append(constraint)
    retval: dict[int, dict[datetime, Actuals]] = {}
    for period_constraints in by_period.values():
        starts = [first_period(constraint, now) for constraint in period_constraints]
        locators = sorted({constraint.resource_locator for constraint in period_constraints})
        actuals = get_hourly_actuals(locators, min(starts))
        for constraint in period_constraints:
            retval[constraint.pk] = actuals[constraint.resource_locator]
    return retval


def limit_or_none(limit: Decimal) -> Optional[float]:
    """
    Convert a budget's limit to a float.

    :param limit: The limit, where 0 means that there is none.
    :returns: The limit, or None if there is none.
    """
    if not limit:
        return None
    return float(limit)


def percent_of(actual: Decimal, limit: Decimal) -> Optional[float]:
    """
    Return spending as a percentage of a limit.

    :param actual: The spending.
    :param limit: The limit, where 0 means that there is none.
    :returns: The percentage, rounded to one decimal place, or None if there is no limit.
    """
    if not limit:
        return None
    retval = round(float(actual / limit * 100), 1)
    return retval


def is_over(actual: Decimal, limit: Decimal) -> bool:
    """
    Return whether spending has reached a limit, by the same rule that enforces budgets.

    :param actual: The spending.
    :param limit: The limit, where 0 means that there is none.
    :returns: True if the spending equals or exceeds the limit, or False if there is no limit.
    """
    if not limit:
        return False
    return actual >= limit


def history_periods(
    constraint: ResourceConstraint, by_hour: dict[datetime, Actuals], now: datetime
) -> list[BudgetHistoryPeriod]:
    """
    Return the spending against an attached budget in each of its most recent billing periods.

    Spending from before the budget took effect is excluded.

    :param constraint: The attached budget.
    :param by_hour: The actuals of the budget's resource, by hour.
    :param now: The time of the report.
    :returns: The periods, oldest first. The last one is the current period.
    """
    budget: Budget = constraint.budget  # type: ignore[assignment]
    current = period_start(budget.period, now)
    spending: dict[datetime, Decimal] = {}
    start = first_period(constraint, now)
    while start <= current:
        spending[start] = Decimal("0")
        start = add_periods(budget.period, start, 1)
    first_hour = period_start(BudgetPeriod.HOUR, constraint.start_date)
    for hour, actuals in by_hour.items():
        period = period_start(budget.period, hour)
        if hour < first_hour or period not in spending:
            continue
        spending[period] += constraint.measure(actuals)
    retval: list[BudgetHistoryPeriod] = []
    for start, actual in spending.items():
        entry = BudgetHistoryPeriod(
            start=start,
            actual=float(actual),
            percent=percent_of(actual, budget.periodic_limit),
            is_over=is_over(actual, budget.periodic_limit),
        )
        retval.append(entry)
    return retval


def resource_labels(record_locators: set[str]) -> dict[str, tuple[str, str]]:
    """
    Return the kinds and names of the resources that budgets are attached to.

    :param record_locators: The resources' record locators.
    :returns: The kind and the name of each resource, by record locator. The kind is the name of the resource's model,
        and the name of a user profile is the username. The name of a deleted resource is empty.
    """
    models = locator_models()
    resources = resolve_resources(record_locators)
    user_locators = [locator for locator in record_locators if kind_of(locator) == USER_PREFIX]
    users = resolve_users(user_locators)
    retval: dict[str, tuple[str, str]] = {}
    for record_locator, resource in resources.items():
        kind = resource.kind
        if kind == API_KEY_PREFIX:
            # the drf app's token model, which is built on this app, so it is named here, not imported.
            kind = "SmarterAuthToken"
        elif kind in models:
            kind = models[kind][0].__name__
        name = resource.name
        if record_locator in users:
            name = users[record_locator].username
        retval[record_locator] = (kind, name)
    return retval


def locked_ids(constraints: list[ResourceConstraint]) -> set[int]:
    """
    Return the ids of the attached budgets that currently block charges to their resource.

    :param constraints: The attached budgets.
    :returns: The ids of the attachments that have an unexpired lock.
    """
    ids = [constraint.pk for constraint in constraints]
    retval: set[int] = set()
    for lock in ResourceLock.objects.filter(resource_constraint_id__in=ids):
        if not lock.is_expired:
            retval.add(lock.resource_constraint_id)  # type: ignore[attr-defined]
    return retval


def history_row(
    constraint: ResourceConstraint,
    label: tuple[str, str],
    by_hour: dict[datetime, Actuals],
    is_locked: bool,
    now: datetime,
) -> BudgetHistoryRow:
    """
    Build one row of the budget history.

    :param constraint: The attached budget.
    :param label: The kind and the name of the budget's resource, from :func:`resource_labels`.
    :param by_hour: The actuals of the budget's resource, by hour.
    :param is_locked: Whether the budget currently blocks charges to the resource.
    :param now: The time of the report.
    :returns: The row.
    """
    budget: Budget = constraint.budget  # type: ignore[assignment]
    periods = history_periods(constraint, by_hour, now)
    current = periods[-1]
    absolute_actual: Optional[Decimal] = None
    absolute_percent: Optional[float] = None
    absolute_over = False
    if budget.absolute_limit:
        absolute_actual = constraint.absolute_actual(now)
        absolute_percent = percent_of(absolute_actual, budget.absolute_limit)
        absolute_over = is_over(absolute_actual, budget.absolute_limit)
    kind, name = label
    over_periods = [period for period in periods if period.is_over]
    retval = BudgetHistoryRow(
        constraint_id=constraint.pk,
        budget_id=budget.pk,
        budget_name=budget.name,
        resource_kind=kind,
        resource_name=name,
        period=budget.period,  # type: ignore[arg-type]
        unit=budget.unit,  # type: ignore[arg-type]
        action=budget.action,  # type: ignore[arg-type]
        start_date=constraint.start_date,
        expires_at=constraint.expires_at,
        is_active=constraint.is_active,
        is_expired=constraint.is_expired(now),
        is_locked=is_locked,
        periodic_limit=limit_or_none(budget.periodic_limit),
        periodic_actual=current.actual,
        periodic_percent=current.percent,
        absolute_limit=limit_or_none(budget.absolute_limit),
        absolute_actual=None if absolute_actual is None else float(absolute_actual),
        absolute_percent=absolute_percent,
        is_over=current.is_over or absolute_over,
        warned_at=constraint.warned_at,
        exceeded_at=constraint.exceeded_at,
        periods_over=len(over_periods),
        periods=periods,
    )
    return retval


def build_budget_history(user_profile: UserProfile, now: Optional[datetime] = None) -> BudgetHistoryReport:
    """
    Build the history of every attached budget that a user may see.

    :param user_profile: The signed-in user's profile.
    :param now: The time of the report, or None for the current time.
    :returns: The report. The budgets that currently exceed a limit are first, then those with the most periods that
        exceeded it, then the others in order of the budget's and the resource's names.
    """
    now = now or timezone.now()
    constraints = visible_attachments(user_profile)
    actuals = hourly_actuals(constraints, now)
    labels = resource_labels({constraint.resource_locator for constraint in constraints})
    locked = locked_ids(constraints)
    rows: list[BudgetHistoryRow] = []
    totals = BudgetHistoryTotals()
    for constraint in constraints:
        label = labels[constraint.resource_locator]
        row = history_row(constraint, label, actuals[constraint.pk], constraint.pk in locked, now)
        rows.append(row)
        totals.attached += 1
        if row.is_over:
            totals.over_now += 1
        if row.is_locked:
            totals.locked += 1
        if row.periods_over:
            totals.with_overruns += 1
    rows.sort(key=lambda row: (not row.is_over, -row.periods_over, row.budget_name, row.resource_name))
    retval = BudgetHistoryReport(scope=usage_scope(user_profile), totals=totals, budgets=rows)
    return retval


__all__ = [
    "build_budget_history",
    "first_period",
    "history_periods",
    "history_row",
    "hourly_actuals",
    "is_over",
    "limit_or_none",
    "locked_ids",
    "percent_of",
    "resource_labels",
    "visible_attachments",
]
