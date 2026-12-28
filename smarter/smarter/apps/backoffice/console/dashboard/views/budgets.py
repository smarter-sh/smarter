# pylint: disable=W0613
"""
The api of the dashboard's budget charts, which compare budgets with actual spending.

- :class:`BudgetsView`: the status of every budget that the user may see, now: each limit, the spending against it, and
  whether the resource is locked.
- :class:`BudgetSeriesView`: the budget and the actual spending of each of the last billing periods of a resource, e.g.
  the last 12 months.
- :class:`BudgetChartView`: the budgets that the Budget vs Actual chart offers, which are fewer: those that probably
  interest the user. See :func:`charted_constraints`.

A user sees the budgets attached to themselves, and to the resources they own. Staff also see those of their account,
its members, and their resources. Superusers see every budget.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.models import (
    ResourceConstraint,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.models.budget import is_visible, resolve_resource
from smarter.apps.core.account.models.charge import get_actuals
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.lib import logging
from smarter.lib.manifest.record_locator import (
    parse_record_locator,
    record_locator_prefix,
)
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)

DEFAULT_PERIODS = 12
"""The number of billing periods of a series, if the request doesn't say."""

MAX_PERIODS = 120
"""The most billing periods that a request may ask for."""

RECENT_ACTIVITY_DAYS = 30
"""How far back a resource's spending makes its budget interesting, for the budgets that the chart offers."""

MAX_CHARTED_BUDGETS = 10
"""The most budgets that the chart offers a staff user or a superuser."""

UNCHARTED_PREFIXES = frozenset({record_locator_prefix(PluginMeta)})
"""
The record locator prefixes of the resources whose budgets the chart never offers: the plugins'.

A plugin's budget is a detail of the LLMClient that calls it, whose own budget is the one of interest. The Budgets page
still lists them.
"""


def _jsonable(data: SmarterDictType) -> SmarterDictType:
    """
    Replace the decimal numbers of a dictionary with floating point ones, which JSON and the charts can use.

    :param data: The dictionary.
    :returns: A copy of it.
    """
    return {key: float(value) if isinstance(value, Decimal) else value for key, value in data.items()}


class BudgetsView(SmarterAuthenticatedWebView):
    """The status of every budget that the user may see."""

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the status of every active budget constraint on a resource that the user may see.

        :param request: The request.
        :returns: A list of the constraints' statuses, as JSON.
        """
        user_profile = UserProfile.get_cached_object(user=get_resolved_user(request.user))  # type: ignore
        constraints = ResourceConstraint.objects.filter(is_active=True).select_related("budget")
        retval = []
        for constraint in constraints:
            if not is_visible(user_profile, constraint.resource_locator):
                continue
            retval.append(_jsonable(constraint.status()))
        return JsonResponse(retval, status=HTTPStatus.OK, safe=False)


def recent_spending(constraint: ResourceConstraint, now: datetime) -> Decimal:
    """
    Return what a budget's resource spent in the last :data:`RECENT_ACTIVITY_DAYS` days, in the budget's unit.

    A resource that used tokens at no cost, e.g. on a free model, spent nothing against a budget in dollars.

    :param constraint: The budget's constraint.
    :param now: The end of the window.
    :returns: The spending, in dollars or tokens, as the budget counts them.
    """
    start = now - timedelta(days=RECENT_ACTIVITY_DAYS)
    actuals = get_actuals(constraint.resource_locator, start, now)
    spending = constraint.measure(actuals)
    return spending


def share_of_limit(constraint: ResourceConstraint, spending: Decimal) -> Decimal:
    """
    Spending as a share of the budget's limit: its periodic limit, or else its absolute limit.

    It ranks budgets in dollars and in tokens alike, the most used first.

    :param constraint: The budget's constraint.
    :param spending: The spending, in the budget's unit.
    :returns: The share, e.g. 0.5 for half of the limit, or the spending itself for a budget without a limit.
    """
    budget = constraint.budget
    limit = budget.periodic_limit  # type: ignore[union-attr]
    if not limit:
        limit = budget.absolute_limit  # type: ignore[union-attr]
    if not limit:
        return spending
    share = spending / limit
    return share


def account_member_locators(user_profile: UserProfile) -> set[str]:
    """
    Return the record locators of the UserProfiles of a user's account.

    :param user_profile: The UserProfile of a user of the account.
    :returns: The record locators of every UserProfile of the account, the user's own included.
    """
    members = UserProfile.objects.filter(account_id=user_profile.account_id)  # type: ignore[attr-defined]
    locators = set()
    for member in members:
        locators.add(member.record_locator)
    return locators


def charted_constraints(user_profile: UserProfile) -> list[ResourceConstraint]:
    """
    Return the active budgets that the Budget vs Actual chart offers a user: those that probably interest them.

    A budget interests a staff user or a superuser when its resource spent against it, in its unit, in the last
    :data:`RECENT_ACTIVITY_DAYS` days. Those are listed the most used first, as a share of their limits, and at most
    :data:`MAX_CHARTED_BUDGETS` of them. A plugin's budget is never one of them (see :data:`UNCHARTED_PREFIXES`).

    - A superuser: the budgets of every resource that spent recently, e.g. an account, a provider, a proxy or an
      LLMClient. Over time there are many accounts, and most are idle.
    - A staff user: their account's budgets, always and first, and those of the users of their account who spent
      recently.
    - Any other user: the budgets that they are subject to themselves, which may be none.

    :param user_profile: The UserProfile of the user.
    :returns: The budgets' constraints, in the order that the chart offers them.
    """
    user = user_profile.user
    now = timezone.now()
    constraints = ResourceConstraint.objects.filter(is_active=True).select_related("budget")
    constraints = constraints.order_by("resource_locator", "budget__name")
    if not user.is_superuser and not user.is_staff:
        own = constraints.filter(resource_locator=user_profile.record_locator)
        return list(own)
    account_locator = user_profile.account.record_locator
    member_locators = account_member_locators(user_profile)
    pinned = []
    ranked = []
    for constraint in constraints:
        locator = constraint.resource_locator
        prefix, _ = parse_record_locator(locator)
        if prefix in UNCHARTED_PREFIXES:
            continue
        if not user.is_superuser:
            if locator == account_locator:
                pinned.append(constraint)
                continue
            if locator not in member_locators:
                continue
        spending = recent_spending(constraint, now)
        if spending <= 0:
            continue
        share = share_of_limit(constraint, spending)
        ranked.append((share, constraint))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    retval = list(pinned)
    for _, constraint in ranked:
        if len(retval) >= MAX_CHARTED_BUDGETS:
            break
        retval.append(constraint)
    return retval


def charted_status(constraint: ResourceConstraint) -> SmarterDictType:
    """
    Return a budget's status, as the chart offers it: with the kind and name of its resource, for its label.

    :param constraint: The budget's constraint.
    :returns: :meth:`ResourceConstraint.status`, with ``resource_kind`` and ``resource_name``, which are None for a
        resource that no longer exists.
    """
    status = _jsonable(constraint.status())
    resource = resolve_resource(constraint.resource_locator)
    resource_kind = None
    resource_name = None
    if resource is not None:
        resource_kind = resource.__class__.__name__
        resource_name = getattr(resource, "name", None)
    status["resource_kind"] = resource_kind
    status["resource_name"] = resource_name
    return status


class BudgetChartView(SmarterAuthenticatedWebView):
    """The budgets that the Budget vs Actual chart offers the user, by :func:`charted_constraints`."""

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the status of each budget that the chart offers the user.

        :param request: The request.
        :returns: A list of :func:`charted_status`, as JSON: empty when no budget applies, and the chart is hidden.
        """
        user_profile = UserProfile.get_cached_object(user=get_resolved_user(request.user))  # type: ignore
        constraints = charted_constraints(user_profile)  # type: ignore[arg-type]
        retval = [charted_status(constraint) for constraint in constraints]
        return JsonResponse(retval, status=HTTPStatus.OK, safe=False)


class BudgetSeriesView(SmarterAuthenticatedWebView):
    """
    The budget versus the actual spending of each of the last billing periods of a resource.

    ``?periods=N`` sets how many billing periods, 12 by default.
    """

    def post(self, request: HttpRequest, resource_locator: str, *args, **kwargs) -> JsonResponse:
        """
        Return the budget versus the actual spending of the resource's last billing periods.

        :param request: The request.
        :param resource_locator: The resource's record locator, from the url.
        :returns: Each of the resource's constraints' status and series, as JSON; ``404`` if the user
            may not see the resource; ``400`` if ``periods`` is not an integer.
        """
        user_profile = UserProfile.get_cached_object(user=get_resolved_user(request.user))  # type: ignore
        if not is_visible(user_profile, resource_locator):
            return JsonResponse({"error": "Not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            requested_periods = int(request.GET.get("periods", DEFAULT_PERIODS))
            periods = max(requested_periods, 1)
            periods = min(periods, MAX_PERIODS)
        except ValueError:
            return JsonResponse({"error": "periods must be an integer."}, status=HTTPStatus.BAD_REQUEST)
        constraints = ResourceConstraint.objects.filter(resource_locator=resource_locator).select_related("budget")
        retval = []
        for constraint in constraints:
            status = _jsonable(constraint.status())
            series = [_jsonable(row) for row in constraint.series(periods=periods)]
            retval.append({"status": status, "series": series})
        return JsonResponse(retval, status=HTTPStatus.OK, safe=False)
