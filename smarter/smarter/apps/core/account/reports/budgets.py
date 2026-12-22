"""
The budget history: which budgets were overrun, and when.

:func:`build_budget_history` has one row per budget that is attached to a resource
(:class:`~smarter.apps.core.account.models.ResourceConstraint`), with the resource's spending in each of its last billing
periods, and which of them reached the limit.

Nothing records a budget's past limits, or its past locks: a row has only when it last warned, and when a limit was
last reached. So the history is computed from the resource's charges, which are kept for ever
(:func:`~smarter.apps.core.account.models.charge.get_hourly_actuals`), and each period is compared with the limit as it is
now. A period from before a limit was raised may have been over then, and not be here.

Who sees which budgets is :func:`~smarter.apps.core.account.models.budget.is_visible`'s decision, as in the console's list
of budgets.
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
from smarter.apps.core.account.reports.charges import (
    API_KEY_PREFIX,
    USER_PREFIX,
    resolve_users,
)
from smarter.lib.reports.engine.resources import (
    kind_of,
    locator_models,
    resolve_resources,
)
from smarter.lib.reports.scope import usage_scope


def visible_attachments(user_profile: UserProfile) -> list[ResourceConstraint]:
    """
    The attached budgets that a user may see.

    :param user_profile: The signed-in user's profile.
    :returns: Them, with their budgets, by the budget's name and the resource's locator.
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
    The beginning of the first billing period of an attached budget's history.

    :param constraint: The attached budget.
    :param now: The time of the report.
    :returns: The beginning of the period that is :data:`BUDGET_HISTORY_PERIODS` periods long ago, or of the one that
        the budget was attached in, or, for an hourly budget, of this month, if that is later.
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
    What the resource of each attached budget spent in each hour of its history, in two queries per billing period.

    :param constraints: The attached budgets.
    :param now: The time of the report.
    :returns: Each one's actuals by hour, by its id.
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
    """A budget's limit as a number, or None for 0, which is no limit."""
    if not limit:
        return None
    return float(limit)


def percent_of(actual: Decimal, limit: Decimal) -> Optional[float]:
    """
    Spending's share of a limit.

    :param actual: The spending.
    :param limit: The limit, 0 for none.
    :returns: The percentage, to one decimal place, or None for no limit.
    """
    if not limit:
        return None
    retval = round(float(actual / limit * 100), 1)
    return retval


def is_over(actual: Decimal, limit: Decimal) -> bool:
    """
    Whether spending has reached a limit, as a budget's enforcement decides it.

    :param actual: The spending.
    :param limit: The limit, 0 for none.
    :returns: True if it has.
    """
    if not limit:
        return False
    return actual >= limit


def history_periods(
    constraint: ResourceConstraint, by_hour: dict[datetime, Actuals], now: datetime
) -> list[BudgetHistoryPeriod]:
    """
    An attached budget's history: the spending of each of its last billing periods.

    :param constraint: The attached budget.
    :param by_hour: Its resource's actuals, by hour.
    :param now: The time of the report.
    :returns: The periods, oldest first, ending with the current one.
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
    The kinds and names of the resources that budgets are attached to.

    :param record_locators: The resources' record locators.
    :returns: Each one's kind, the name of its model, and its name. A user's is their username, and a deleted
        resource's is empty.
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
    The attached budgets that block charges to their resource now.

    :param constraints: The attached budgets.
    :returns: The ids of those with a lock that hasn't expired.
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
    One row of the budget history.

    :param constraint: The attached budget.
    :param label: Its resource's kind and name.
    :param by_hour: Its resource's actuals, by hour.
    :param is_locked: Whether it blocks charges to the resource.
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
    The history of every attached budget that a user may see.

    :param user_profile: The signed-in user's profile.
    :param now: The time of the report; now, by default.
    :returns: The report. Its rows are those that are over a limit now, then those with the most periods over, then
        by the budget's and the resource's names.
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
