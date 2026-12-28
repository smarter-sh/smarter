"""
The ResourceConstraint model: one budget applied to one resource, and the comparison of its spending to the limits.

Thirty students can share the budget "$10 per month", but each of them has their own spending, and each can run out on a
different day. A :class:`ResourceConstraint` keeps that record for one of them.

:meth:`ResourceConstraint.evaluate` is where a budget takes effect. It adds up the resource's charges, and when a limit
is reached it creates a :class:`~smarter.apps.core.account.models.budget.ResourceLock`. It removes the lock when the
limit no longer applies.
"""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from django.db import models
from django.utils import timezone

from smarter.apps.core.account.models.charge import Actuals, get_actuals
from smarter.apps.core.account.signals import (
    budget_exceeded,
    budget_released,
    budget_warning,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.models import TimestampedModel
from smarter.lib.typing import SmarterDictType

from .budget import Budget, BudgetAction, BudgetUnit
from .periods import BUDGET_PERIOD_ADJECTIVES, add_periods, period_start

if TYPE_CHECKING:
    from .lock import ResourceLock


def _percent(actual: Decimal, limit: Decimal) -> Optional[float]:
    """
    Return an amount as a percentage of a limit, to one decimal place.

    :param actual: The amount.
    :param limit: The limit.
    :returns: The percentage, or None if the limit is 0, which means that there is no limit.
    """
    return round(float(actual / limit * 100), 1) if limit else None


class ResourceConstraint(TimestampedModel):
    """
    One budget as it applies to one resource: the allowance of a particular student, LLMClient or API key.

    A :class:`~smarter.apps.core.account.models.budget.Budget` is a policy, e.g. "$10 per month". A ResourceConstraint
    is that policy applied to somebody or something: "Ana may spend $10 per month, starting on September 1, and was
    warned on the 24th". A class of thirty students who share a budget therefore has one Budget and thirty
    ResourceConstraints, and each of them records its own dates and warnings.

    A resource can have several constraints at the same time, such as an hourly limit on tokens and a monthly limit on
    cost. Each is enforced separately, and any of them can lock the resource.

    :meth:`~smarter.apps.core.account.models.budget.Budget.attach` creates the constraint, once per budget and resource.
    The constraint is evaluated when it is saved, when its budget is saved, when a charge to the resource is created,
    and every hour.

    **Fields**

    - ``budget``: the :class:`~smarter.apps.core.account.models.budget.Budget`.
    - ``resource_locator``: the record locator of the resource, e.g. ``llmclient-rc2x``. It is text rather than a
      foreign key, because the resource can be of any model. It is not this row's own ``record_locator``.
    - ``is_active``: whether the budget is enforced. When it is False, the lock is removed.
    - ``start_date``: when the budget began to apply. Earlier charges don't count, even in the first billing period.
    - ``warned_at`` and ``exceeded_at``: when ``budget_warning`` and ``budget_exceeded`` were last sent, so that neither
      is repeated in the same billing period.

    **Methods to start with**

    - :meth:`evaluate` compares the spending to the limits, and locks or unlocks the resource.
    - :meth:`status` returns the budget, the spending and the lock as a dict, for the console and the API.
    - :meth:`series` returns the spending of the last billing periods, for a chart.

    Most methods take ``now``, which defaults to the current time.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["budget", "resource_locator"], name="account_resourceconstraint_unique"),
        ]

    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        null=True,
        related_name="constraints",
        help_text="The budget that is enforced on the resource.",
    )
    resource_locator = models.CharField(
        max_length=255,
        db_index=True,
        help_text="The TimestampedModel.record_locator of the resource that this constraint is associated with.",
    )
    is_active = models.BooleanField(default=True, help_text="Whether the budget is enforced.")
    start_date = models.DateTimeField(
        default=timezone.now,
        help_text="When the budget began to apply to the resource. The duration and the absolute limit count from here.",
    )
    warned_at = models.DateTimeField(
        null=True, blank=True, help_text="When the budget_warning signal was last sent for this resource."
    )
    exceeded_at = models.DateTimeField(
        null=True, blank=True, help_text="When the budget_exceeded signal was last sent for this resource."
    )

    def __str__(self) -> str:
        """
        Return the budget and the resource to which it applies.

        :returns: The text, in the format ``<budget> -> <record locator>``.
        """
        return f"{self.budget} -> {self.resource_locator}"

    def validate(self):
        """
        Check that the constraint has a budget and a resource locator.

        :raises SmarterValueError: If either is missing.
        """
        super().validate()
        if self.budget_id is None:  # type: ignore[attr-defined]
            raise SmarterValueError("A resource constraint requires a budget.")
        if not self.resource_locator:
            raise SmarterValueError("A resource constraint requires a resource_locator.")

    # -------------------------------------------------------------------------
    # budget vs actual
    # -------------------------------------------------------------------------
    @property
    def expires_at(self) -> Optional[datetime]:
        """
        Return when the budget's duration ends for this resource.

        The duration counts whole billing periods, from the beginning of the period that contains the start date.

        :returns: The time, or None if the budget has no duration.
        """
        if not self.budget.duration:  # type: ignore[union-attr]
            return None
        period = self.budget.period  # type: ignore[union-attr]
        return add_periods(period, period_start(period, self.start_date), self.budget.duration)  # type: ignore[union-attr]

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        """
        Return whether the budget's duration has ended, after which the budget no longer applies.

        :param now: The time to check. Defaults to now.
        :returns: False if the budget has no duration.
        """
        expires_at = self.expires_at
        return expires_at is not None and (now or timezone.now()) >= expires_at

    def current_period(self, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
        """
        Return the beginning and the end of a billing period.

        :param now: A time in the period. Defaults to now.
        :returns: The beginning, and the end, which is the beginning of the next period.
        """
        start = period_start(self.budget.period, now or timezone.now())  # type: ignore[union-attr]
        return start, add_periods(self.budget.period, start, 1)  # type: ignore[union-attr]

    def measure(self, actuals: Actuals) -> Decimal:
        """
        Return some spending in the budget's unit.

        :param actuals: The spending.
        :returns: The tokens, or the cost in USD.
        """
        if self.budget.unit == BudgetUnit.TOKENS:  # type: ignore[union-attr]
            return Decimal(actuals.total_tokens)
        return actuals.total_cost

    def periodic_actual(self, now: Optional[datetime] = None) -> Decimal:
        """
        Return the resource's spending in a billing period, up to a time.

        Charges from before the start date don't count.

        :param now: A time in the period. Defaults to now.
        :returns: The spending, in the budget's unit.
        """
        now = now or timezone.now()
        start, _ = self.current_period(now)
        return self.measure(get_actuals(self.resource_locator, max(start, self.start_date), now))

    def absolute_actual(self, now: Optional[datetime] = None) -> Decimal:
        """
        Return the resource's spending since the start date.

        :param now: The time up to which charges count. Defaults to now.
        :returns: The spending, in the budget's unit.
        """
        return self.measure(get_actuals(self.resource_locator, self.start_date, now or timezone.now()))

    def status(self, now: Optional[datetime] = None) -> SmarterDictType:
        """
        Describe the budget, the resource's spending and its lock, for the web console, the API and the reports.

        The method queries the charges each time.

        :param now: The time to describe. Defaults to now.
        :returns: The budget's settings; the current period; for each limit, the spending and its percentage of the
            limit, which is None if there is no limit; and whether the resource is locked, with the lock's reason.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        start, end = self.current_period(now)
        periodic_actual = self.periodic_actual(now)
        absolute_actual = self.absolute_actual(now)
        lock = self.locks.first()  # type: ignore[attr-defined]
        return {
            "budget": budget.name,
            "resource_locator": self.resource_locator,
            "is_active": self.is_active,
            "unit": budget.unit,
            "period": budget.period,
            "action": budget.action,
            "start_date": self.start_date,
            "expires_at": self.expires_at,
            "is_expired": self.is_expired(now),
            "period_start": start,
            "period_end": end,
            "periodic_limit": budget.periodic_limit,
            "periodic_actual": periodic_actual,
            "periodic_percent": _percent(periodic_actual, budget.periodic_limit),
            "absolute_limit": budget.absolute_limit,
            "absolute_actual": absolute_actual,
            "absolute_percent": _percent(absolute_actual, budget.absolute_limit),
            "is_locked": lock is not None and not lock.is_expired,
            "lock_reason": lock.reason if lock else None,
        }

    def series(self, periods: int = 12, now: Optional[datetime] = None) -> list[SmarterDictType]:
        """
        Return the budget and the spending of each of the last billing periods, for a chart.

        It has fewer periods when the budget was attached more recently: the first one contains the start date. Each
        period costs two queries.

        :param periods: The most periods to return, the current one included.
        :param now: A time in the last period. Defaults to now.
        :returns: One dict per period, the oldest first. ``budget`` is the periodic limit, and ``actual`` the spending
            in the budget's unit.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        current, _ = self.current_period(now)
        first = max(add_periods(budget.period, current, 1 - periods), period_start(budget.period, self.start_date))
        retval = []
        start = first
        while start <= current:
            end = add_periods(budget.period, start, 1)
            actuals = get_actuals(self.resource_locator, max(start, self.start_date), min(end, now))
            retval.append(
                {
                    "period_start": start,
                    "period_end": end,
                    "budget": budget.periodic_limit,
                    "actual": self.measure(actuals),
                    "total_tokens": actuals.total_tokens,
                    "total_cost": actuals.total_cost,
                }
            )
            start = end
        return retval

    # -------------------------------------------------------------------------
    # enforcement
    # -------------------------------------------------------------------------
    def evaluate(self, now: Optional[datetime] = None) -> Optional["ResourceLock"]:
        """
        Compare the spending to the budget, and lock or unlock the resource.

        - When the budget is inactive, or its duration has ended, the lock is removed.
        - When a limit is reached, a budget that blocks creates or updates the lock. A budget that only warns sends
          ``budget_exceeded``, once per billing period.
        - When no limit is reached, the lock is removed. If the spending has reached the warning threshold,
          ``budget_warning`` is sent, once per billing period.

        **Signals:** ``budget_exceeded`` is sent for a new lock, and ``budget_released`` when a lock is removed.

        :param now: The time of the evaluation. Defaults to now.
        :returns: The resource's lock, or None if it isn't locked by this budget.
        """
        now = now or timezone.now()
        budget: Budget = self.budget  # type: ignore[assignment]
        lock: Optional["ResourceLock"] = self.locks.first()  # type: ignore[attr-defined]
        if not self.is_active or self.is_expired(now):
            self._release(lock)
            return None

        period_begins, period_ends = self.current_period(now)
        periodic_actual = self.periodic_actual(now) if budget.periodic_limit else Decimal("0")
        absolute_actual = self.absolute_actual(now) if budget.absolute_limit else Decimal("0")
        reason, expiration_date, actual, limit = self._limit_reached(
            budget, periodic_actual, absolute_actual, period_ends
        )

        if reason and budget.action == BudgetAction.BLOCK:
            return self._block(lock, reason, expiration_date, actual, limit, now)

        self._release(lock)
        if reason:
            # BudgetAction.WARN
            if self.exceeded_at is None or self.exceeded_at < period_begins:
                self._exceeded(None, reason, actual, limit, now)
            return None

        self._warn_if_near_limit(budget, periodic_actual, absolute_actual, period_begins, now)
        return None

    def _release(self, lock: Optional["ResourceLock"]) -> None:
        """
        Remove the resource's lock, if it has one, and send ``budget_released``.

        :param lock: The resource's lock, or None.
        """
        if lock:
            lock.delete()
            budget_released.send(sender=self.__class__, resource_constraint=self)

    def _limit_reached(
        self,
        budget: Budget,
        periodic_actual: Decimal,
        absolute_actual: Decimal,
        period_ends: datetime,
    ) -> tuple[Optional[str], Optional[datetime], Decimal, Decimal]:
        """
        Return the limit that the spending has reached: the absolute one if both have been.

        :param budget: The budget.
        :param periodic_actual: The spending in the current billing period.
        :param absolute_actual: The spending since the start date.
        :param period_ends: The end of the current billing period.
        :returns: The reason for a lock, or None if no limit is reached; when a lock would expire, or None if it
            wouldn't; the spending; and the limit. A lock expires no later than the budget does.
        """
        reason, expiration_date, actual, limit = None, None, Decimal("0"), Decimal("0")
        if budget.absolute_limit and absolute_actual >= budget.absolute_limit:
            actual, limit = absolute_actual, budget.absolute_limit
            reason = f"Budget {budget.name}: the limit of {budget.format_amount(limit)} has been reached ({budget.format_amount(actual)} since {self.start_date:%Y-%m-%d})."
        elif budget.periodic_limit and periodic_actual >= budget.periodic_limit:
            actual, limit = periodic_actual, budget.periodic_limit
            expiration_date = period_ends
            period_adjective = BUDGET_PERIOD_ADJECTIVES[budget.period]
            reason = f"Budget {budget.name}: the {period_adjective} limit of {budget.format_amount(limit)} has been reached ({budget.format_amount(actual)} this {budget.period}). It renews at {period_ends:%Y-%m-%d %H:%M %Z}."

        expires_at = self.expires_at
        if reason and expires_at:
            # the lock ends no later than the budget does.
            expiration_date = min(expiration_date, expires_at) if expiration_date else expires_at
        return reason, expiration_date, actual, limit

    # pylint: disable=too-many-arguments
    def _block(
        self,
        lock: Optional["ResourceLock"],
        reason: str,
        expiration_date: Optional[datetime],
        actual: Decimal,
        limit: Decimal,
        now: datetime,
    ) -> "ResourceLock":
        """
        Lock the resource, or update its lock if the reason or the expiration date changed.

        A new lock sends ``budget_exceeded``.

        :param lock: The resource's lock, or None.
        :param reason: A sentence that names the limit that was reached.
        :param expiration_date: When the lock expires, or None if it doesn't.
        :param actual: The spending.
        :param limit: The limit that the spending reached.
        :param now: The time of the evaluation.
        :returns: The resource's lock.
        """
        # lock.py imports this module, so it can be imported only when the method runs.
        # pylint: disable=import-outside-toplevel
        from .lock import ResourceLock

        if lock is None:
            lock = ResourceLock.objects.create(
                resource_constraint=self,
                resource_locator=self.resource_locator,
                expiration_date=expiration_date,
                reason=reason,
            )
            self._exceeded(lock, reason, actual, limit, now)
        elif lock.reason != reason or lock.expiration_date != expiration_date:
            lock.reason = reason
            lock.expiration_date = expiration_date
            lock.save()
        return lock

    def _warn_if_near_limit(
        self,
        budget: Budget,
        periodic_actual: Decimal,
        absolute_actual: Decimal,
        period_begins: datetime,
        now: datetime,
    ) -> None:
        """
        Send ``budget_warning`` if the spending has reached the budget's warning threshold, once per billing period.

        The periodic limit is checked first, and then the absolute one. At most one signal is sent, for the first limit
        whose threshold was reached.

        :param budget: The budget.
        :param periodic_actual: The spending in the current billing period.
        :param absolute_actual: The spending since the start date.
        :param period_begins: The beginning of the current billing period.
        :param now: The time of the evaluation.
        """
        for actual, limit in ((periodic_actual, budget.periodic_limit), (absolute_actual, budget.absolute_limit)):
            if budget.warning_threshold and limit and actual >= limit * budget.warning_threshold / 100:
                if self.warned_at is None or self.warned_at < period_begins:
                    ResourceConstraint.objects.filter(pk=self.pk).update(warned_at=now)
                    self.warned_at = now
                    budget_warning.send(sender=self.__class__, resource_constraint=self, actual=actual, limit=limit)
                break

    def _exceeded(
        self, lock: Optional["ResourceLock"], reason: str, actual: Decimal, limit: Decimal, now: datetime
    ) -> None:
        """
        Record that the budget was exceeded, and send ``budget_exceeded``.

        :param lock: The new lock, or None if the budget only warns.
        :param reason: A sentence that names the limit that was reached.
        :param actual: The spending.
        :param limit: The limit that the spending reached.
        :param now: The time of the evaluation.
        """
        # update() rather than save(), so that the post_save receiver does not evaluate again.
        ResourceConstraint.objects.filter(pk=self.pk).update(exceeded_at=now)
        self.exceeded_at = now
        budget_exceeded.send(
            sender=self.__class__, resource_constraint=self, lock=lock, reason=reason, actual=actual, limit=limit
        )


__all__ = [
    "ResourceConstraint",
]
