"""
Which budget stops a prompt first.

A prompt must respect the budgets of everything that it is charged to. :func:`budget_checks` lists them, as the prompt
itself is checked: for an LLMClient, from
:func:`~smarter.apps.backoffice.provider.services.text_completion.lib.budgets.prompt_budget_resources`, and for a Proxy, from
:func:`~smarter.apps.backoffice.proxy.services.budget_resource_locators`.

What has been spent is the budgets' own count. When a budget will stop prompts is an estimate: it supposes that
spending goes on at the pace of the current billing period, or for a limit on the total, at the pace since the budget
was attached.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal, Optional

from django.http import HttpRequest
from django.utils import timezone

from smarter.apps.backoffice.dashboard.diagrams.accounts import NamedAccounts
from smarter.apps.backoffice.dashboard.diagrams.contract import (
    BudgetCheck,
    BudgetChecks,
    BudgetedRole,
    BudgetGauge,
    BudgetRef,
)
from smarter.apps.backoffice.dashboard.diagrams.prompt_path import (
    NOT_TOOLS,
    PromptTarget,
    reference_nodes,
    references_of,
    target_kind,
)
from smarter.apps.backoffice.dashboard.resource_detail import row_kind
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.services.text_completion.lib.budgets import (
    prompt_budget_resources,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.services import budget_resource_locators
from smarter.apps.core.account.models import (
    Account,
    Budget,
    BudgetAction,
    ResourceConstraint,
    UserProfile,
)
from smarter.apps.core.account.models.budget import (
    get_resource_lock_message,
    is_visible,
    resolve_resource,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.models import TimestampedModel

Payer = Literal["you", "owner"]

MIN_SHARE_OF_PERIOD = Decimal("0.05")
"""How much of a billing period must have passed before its pace says anything."""
MIN_TIME_OF_TOTAL = timedelta(days=1)
"""How long a limit on the total must have applied before its pace says anything."""
MAX_FORECAST = timedelta(days=365)
"""How far ahead the pace of now says anything."""


def forecast(
    limit: Decimal, actual: Decimal, since: datetime, now: datetime, min_elapsed: timedelta
) -> Optional[datetime]:
    """
    Say when spending reaches a limit, if it goes on at the pace that it has had.

    :param limit: The limit.
    :param actual: What was spent.
    :param since: When the spending began to count.
    :param now: The time.
    :param min_elapsed: How long it must have counted for the pace to say anything.
    :returns: When it reaches the limit, or None if it never does, or it is too early to say, or more than
        :data:`MAX_FORECAST` away. A limit that is reached already is reached now.
    """
    if actual >= limit:
        return now
    elapsed = now - since
    if actual <= 0 or elapsed < min_elapsed:
        return None
    left = limit - actual
    seconds = elapsed.total_seconds() * float(left / actual)
    if seconds > MAX_FORECAST.total_seconds():
        return None
    return now + timedelta(seconds=seconds)


def gauge_of(
    budget: Budget,
    actual: Decimal,
    limit: Decimal,
    stops_at: Optional[datetime],
    renews_at: Optional[datetime],
) -> BudgetGauge:
    """
    Return the gauge of one limit of a budget.

    :param budget: The budget.
    :param actual: What was spent.
    :param limit: The limit.
    :param stops_at: When spending reaches the limit, or None.
    :param renews_at: When the billing period ends, or None for a limit on the total.
    :returns: The gauge.
    """
    is_warn_only = budget.action == BudgetAction.WARN
    return BudgetGauge(
        budget=budget.name,
        unit=budget.unit,  # type: ignore[arg-type]
        period=budget.period if renews_at else None,  # type: ignore[arg-type]
        limit=float(limit),
        actual=float(actual),
        percent=round(float(actual / limit * 100), 1),
        warning_percent=budget.warning_threshold,
        is_warn_only=is_warn_only,
        renews_at=renews_at,
        stops_at=None if is_warn_only else stops_at,
        message=budget.message or None,
    )


def gauges_of(constraint: ResourceConstraint, now: datetime) -> list[BudgetGauge]:
    """
    Return the gauges of a budget that is attached to a resource: one for each limit that it has.

    :param constraint: The budget, as it is attached.
    :param now: The time.
    :returns: The gauges, or none if the budget has no limit, or its duration has ended.
    """
    budget = constraint.budget
    if budget is None or constraint.is_expired(now):
        return []
    gauges = []
    if budget.periodic_limit:
        period_begins, period_ends = constraint.current_period(now)
        actual = constraint.periodic_actual(now)
        since = max(period_begins, constraint.start_date)
        min_elapsed = (period_ends - period_begins) * float(MIN_SHARE_OF_PERIOD)
        stops_at = forecast(budget.periodic_limit, actual, since, now, min_elapsed)
        if stops_at and stops_at >= period_ends:
            # the period ends first, and the count starts again.
            stops_at = None
        gauges.append(gauge_of(budget, actual, budget.periodic_limit, stops_at, period_ends))
    if budget.absolute_limit:
        actual = constraint.absolute_actual(now)
        stops_at = forecast(budget.absolute_limit, actual, constraint.start_date, now, MIN_TIME_OF_TOTAL)
        gauges.append(gauge_of(budget, actual, budget.absolute_limit, stops_at, None))
    expires_at = constraint.expires_at
    for gauge in gauges:
        if expires_at and gauge.stops_at and gauge.stops_at >= expires_at:
            gauge.stops_at = None
    return gauges


def role_of(resource: TimestampedModel) -> BudgetedRole:
    """
    Say what a resource is to a prompt that is charged to it.

    :param resource: The resource.
    :returns: Its role.
    """
    roles: list[tuple[type, BudgetedRole]] = [
        (Provider, "provider"),
        (LLMClient, "llmclient"),
        (Proxy, "proxy"),
        (UserProfile, "user"),
        (Account, "account"),
    ]
    for model, role in roles:
        if isinstance(resource, model):
            return role
    return "tool"


class BudgetChecksBuilder:
    """
    Describes the budgets that a prompt must respect, as a user may see them.

    :param request: The request of the user, who may read the LLMClient or Proxy.
    :param target: The LLMClient or Proxy that the prompt is sent to.
    :param reader: The user's profile.
    :param payer: Who pays for the prompt: the user, as in the workbench, or the LLMClient's owner, as once it is
        deployed. A Proxy's caller always pays.
    """

    def __init__(self, request: HttpRequest, target: PromptTarget, reader: UserProfile, payer: Payer = "you"):
        self.request = request
        self.target = target
        self.reader = reader
        self.now = timezone.now()
        self.accounts = NamedAccounts(reader.user)
        owner = target.user_profile
        self.has_other_payer = isinstance(target, LLMClient) and owner.pk != reader.pk
        self.payer: Payer = payer if self.has_other_payer else "you"
        self.billed = owner if self.payer == "owner" else reader
        self.references = references_of(target)

    def budgeted_resources(self) -> list[TimestampedModel]:
        """
        Return what a prompt is charged to, in the order in which their budgets are checked.

        :returns: The resources, without the api key of the request, which the diagram can't know.
        """
        if isinstance(self.target, Proxy):
            locators = budget_resource_locators(self.target, self.billed)
            resolved = [resolve_resource(locator) for locator in locators]
            return [resource for resource in resolved if resource is not None]
        provider: Optional[Provider] = None
        for kind, rows in self.references:
            if kind == SAMKinds.PROVIDER.value:
                provider = next(iter(rows), None)  # type: ignore[assignment]
        return prompt_budget_resources(provider, self.target, self.billed)

    def name_of(self, resource: TimestampedModel) -> Optional[str]:
        """
        Return the name of a resource, if the user may know it.

        :param resource: The resource.
        :returns: The name, or None.
        """
        if isinstance(resource, Account):
            return self.accounts.name_of(resource)
        if isinstance(resource, UserProfile):
            return resource.user.get_full_name() or resource.user.username
        if isinstance(resource, Provider):
            readable = Provider.objects.filter(pk=resource.pk).with_read_permission_for(self.reader.user)  # type: ignore[attr-defined]
            return resource.name if readable.exists() else None
        return getattr(resource, "name", None)

    def check(self, resource: TimestampedModel) -> BudgetCheck:
        """
        Describe the budgets of a resource.

        :param resource: The resource.
        :returns: Its budgets, or only that the user may not see them. Either way, it says what a prompt is told now.
        """
        locator = resource.record_locator
        retval = BudgetCheck(
            role=role_of(resource),
            name=self.name_of(resource),
            stopped_message=get_resource_lock_message(locator),
        )
        if not is_visible(self.reader, locator):
            retval.is_hidden = True
            return retval
        constraints = ResourceConstraint.objects.filter(resource_locator=locator, is_active=True)
        for constraint in constraints.select_related("budget").order_by("pk"):
            retval.gauges.extend(gauges_of(constraint, self.now))
        return retval

    def tool_checks(self) -> list[BudgetCheck]:
        """
        Describe the tools that have a budget that the user may see.

        :returns: Their budgets. A tool whose budget is spent is refused, and the prompt goes on without it.
        """
        retval = []
        for kind, rows in self.references:
            for row in rows:
                own_kind = row_kind(kind, row)
                if own_kind in NOT_TOOLS or not isinstance(row, TimestampedModel):
                    continue
                check = self.check(row)
                if not check.gauges:
                    continue
                nodes = reference_nodes(self.request, self.target, [(own_kind, [row])])
                check.name = nodes[0].name if nodes else None
                retval.append(check)
        return retval

    @staticmethod
    def first_stop(checks: list[BudgetCheck]) -> Optional[BudgetRef]:
        """
        Say what stops prompts now, or else what will first.

        :param checks: What a prompt is checked against, in order.
        :returns: The check, and its gauge unless the user may not see it, or None if nothing will.
        """
        for check_index, check in enumerate(checks):
            if check.stopped_message is None:
                continue
            blocking = [gauge for gauge in check.gauges if not gauge.is_warn_only]
            if not blocking:
                return BudgetRef(check=check_index)
            fullest = max(blocking, key=lambda gauge: gauge.percent)
            return BudgetRef(check=check_index, gauge=check.gauges.index(fullest))
        first: Optional[BudgetRef] = None
        first_at: Optional[datetime] = None
        for check_index, check in enumerate(checks):
            for gauge_index, gauge in enumerate(check.gauges):
                if gauge.stops_at is None:
                    continue
                if first_at is None or gauge.stops_at < first_at:
                    first_at = gauge.stops_at
                    first = BudgetRef(check=check_index, gauge=gauge_index)
        return first

    def build(self) -> BudgetChecks:
        """
        Describe the budgets.

        :returns: The budgets that a prompt must respect, and which stops it first.
        """
        checks = [self.check(resource) for resource in self.budgeted_resources()]
        is_stopped = any(check.stopped_message is not None for check in checks)
        first = self.first_stop(checks)
        if isinstance(self.target, Proxy) or self.payer == "owner":
            # a request may carry any api key, and each can have budgets of its own.
            checks.append(BudgetCheck(role="api_key"))
        return BudgetChecks(
            kind=target_kind(self.target),
            name=self.target.name,
            payer=self.payer,
            has_other_payer=self.has_other_payer,
            checks=checks,
            tools=self.tool_checks() if isinstance(self.target, LLMClient) else [],
            is_stopped=is_stopped,
            first=first,
        )


def budget_checks(
    request: HttpRequest, target: PromptTarget, reader: UserProfile, payer: Payer = "you"
) -> BudgetChecks:
    """
    Describe the budgets that a prompt must respect, and which stops it first.

    :param request: The request of the user, who may read the LLMClient or Proxy.
    :param target: The LLMClient or Proxy that the prompt is sent to.
    :param reader: The user's profile.
    :param payer: Who pays for the prompt. See :class:`BudgetChecksBuilder`.
    :returns: The budgets.
    """
    return BudgetChecksBuilder(request, target, reader, payer).build()


__all__ = ["BudgetChecksBuilder", "Payer", "budget_checks", "forecast", "gauges_of"]
