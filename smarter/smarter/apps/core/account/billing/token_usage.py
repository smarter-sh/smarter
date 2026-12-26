"""
Token usage: how many tokens a user's LLM requests used, and what they cost, over a recent range of time.

A user can see their consumption as a chart on the web console's dashboard
(:class:`~smarter.apps.backoffice.console.dashboard.views.charges.ChargesView`), or request the same figures from the
REST api at ``GET /api/v1/accounts/usage/`` (:class:`~smarter.apps.core.account.api.v1.views.usage.TokenUsageView`).
Both call this module, so they always agree.

**How it works**

1. Each LLM request creates a :class:`~smarter.apps.core.account.models.Charge` for each resource that it is charged to.
   One of them is the user's :class:`~smarter.apps.core.account.models.UserProfile`.
2. Every hour, Celery Beat adds the new charges to :class:`~smarter.apps.core.account.models.AggregatedCharges`. It then
   deletes them, except those of journaled requests, which it keeps and marks as aggregated.
3. :func:`token_usage_series` divides the range that the client chose, e.g. the last 24 hours, into periods
   (:class:`TokenUsageWindow`). For each period, :func:`~smarter.apps.core.account.models.get_actuals` adds up the
   aggregated charges and the charges that aren't aggregated yet, as it does for budgets.

The charges of the current hour are therefore included before they are aggregated. The result is cached for five
minutes, so the newest point can lag by that much.
"""

from datetime import datetime
from typing import Literal, Optional

from cache_results import cache_results
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.core.account.models import get_actuals
from smarter.apps.core.account.models.budget import (
    BudgetPeriod,
    add_periods,
    period_start,
)

TOKEN_USAGE_CACHE_TIMEOUT = 5 * 60  # seconds. the chart's newest point may be five minutes behind.

TokenUsagePeriod = Literal["hour", "day", "month"]


class TokenUsageWindow:
    """
    The time ranges over which Smarter can report a user's token usage, such as the last 24 hours or the last 12 months.

    A client chooses a range by its key, called the periodicity, e.g. ``7_days``. The Token Usage chart on the web
    console's dashboard and the REST API's ``GET /api/v1/accounts/usage/`` both accept these keys, and use
    :attr:`DEFAULT` when the request names none. The class is a namespace of constants, and is never instantiated.

    :attr:`WINDOWS` maps each key to the length of time that one point of the chart covers, and the number of points:

    ============== ========= ====== ===========================================
    Key            Period    Points Range
    ============== ========= ====== ===========================================
    ``12_hours``   ``hour``  12     The current hour and the 11 before it
    ``24_hours``   ``hour``  24     The current hour and the 23 before it
    ``7_days``     ``day``   7      Today and the 6 days before it
    ``1_month``    ``day``   30     Today and the 29 days before it
    ``1_year``     ``month`` 12     The current month and the 11 before it
    ============== ========= ====== ===========================================

    Every range ends with the current period, which is incomplete, so the newest point is usually lower than the others.
    ``1_month`` is always 30 days, whatever the length of the calendar month. Hours, days and months are those of the
    platform's time zone, ``settings.TIME_ZONE``, which is UTC, and not of the user's.

    No period is shorter than an hour, because Celery Beat adds up the charges by the hour, and only these totals are
    kept for every request. The totals of earlier months are kept by the day, at midnight. An hourly range that reaches
    into the previous month therefore doesn't show at which hours of that month the tokens were used.

    :meth:`get` returns the period and the number of points for a key, and raises ``ValueError`` for an unknown key.
    :func:`build_token_usage_series` calls it to build the points::

        TokenUsageWindow.get("7_days")  # ("day", 7)
    """

    HALF_DAY = "12_hours"
    DAY = "24_hours"
    WEEK = "7_days"
    MONTH = "1_month"
    YEAR = "1_year"

    DEFAULT = DAY

    WINDOWS: dict[str, tuple[TokenUsagePeriod, int]] = {
        HALF_DAY: ("hour", 12),
        DAY: ("hour", 24),
        WEEK: ("day", 7),
        MONTH: ("day", 30),
        YEAR: ("month", 12),
    }

    @classmethod
    def get(cls, periodicity: str) -> tuple[TokenUsagePeriod, int]:
        """
        Return the period that each point of a range covers, and the number of points.

        :param periodicity: The range's key, e.g. ``"24_hours"``.
        :returns: The period, ``"hour"``, ``"day"`` or ``"month"``, and the number of points.
        :raises ValueError: If the key is not in :attr:`WINDOWS`. The message lists the valid keys.
        """
        try:
            return cls.WINDOWS[periodicity]
        except KeyError as e:
            raise ValueError(f"Unknown periodicity: {periodicity}. Use one of {', '.join(cls.WINDOWS)}.") from e


class TokenUsagePoint(BaseModel):
    """
    One point of a token usage report: the tokens that were used in one hour, day or month, and what they cost.

    A ``TokenUsageSeries`` contains one for each period of the range that the client chose. A period in which nothing
    was charged still has a point, whose numbers are all zero, so that a client can draw the points without filling
    gaps.

    **Fields**

    - ``period_start``: when the period begins. It ends where the next point begins. The last point covers the current
      period, which is incomplete.
    - ``records``: the number of charges in the period. This can differ from the number of prompts, because one prompt
      can cause several LLM calls.
    - ``prompt_tokens`` and ``completion_tokens``: the tokens sent to the LLMs, and the tokens they generated.
    - ``total_tokens``: all tokens charged in the period.
    - ``total_cost``: the price of the tokens in US dollars. A model for which the platform has no price costs nothing.
    """

    model_config = ConfigDict(extra="forbid")

    period_start: datetime = Field(..., description="The start of the period, in UTC.")
    records: int = Field(..., description="How many charges the period has.")
    prompt_tokens: int = Field(..., description="The tokens of the prompts.")
    completion_tokens: int = Field(..., description="The tokens of the completions.")
    total_tokens: int = Field(..., description="Every token of the period.")
    total_cost: float = Field(..., description="The period's cost, in US dollars.")


class TokenUsageSeries(BaseModel):
    """
    A user's token usage over a range of time, such as the last 24 hours, as one point per hour, day or month.

    ``GET /api/v1/accounts/usage/`` returns it for the user who sent the request, and the Token Usage chart on the web
    console's dashboard draws it. It counts what was charged to that user, not to the whole account. The response is
    cached for five minutes, so very recent requests can be missing.

    **Fields**

    - ``periodicity``: the range that the client requested: ``12_hours``, ``24_hours``, ``7_days``, ``1_month`` or
      ``1_year``.
    - ``period``: the length of time that each point covers: ``hour``, ``day`` or ``month``. It follows from
      ``periodicity``. For example, ``7_days`` has one point per ``day``.
    - ``points``: the points, oldest first. The number depends only on ``periodicity``, e.g. 24 for ``24_hours``,
      because periods without usage are included.
    """

    model_config = ConfigDict(extra="forbid")

    periodicity: str = Field(..., description="The window, e.g. 24_hours. See TokenUsageWindow.")
    period: TokenUsagePeriod = Field(..., description="The period of each point.")
    points: list[TokenUsagePoint] = Field(..., description="One point per period, oldest first.")


def build_token_usage_series(
    resource_locator: str, periodicity: str, now: Optional[datetime] = None
) -> TokenUsageSeries:
    """
    Return the tokens that a resource used in each period of a range, oldest first.

    A period without charges becomes a point of zeros, so that the chart's time axis has no gaps. Each point costs two
    queries, so callers use the cached :func:`token_usage_series`.

    :param resource_locator: The record locator of the resource whose charges are counted, e.g. a UserProfile's.
    :param periodicity: The range's key, e.g. ``"24_hours"``. See :class:`TokenUsageWindow`.
    :param now: The end of the range, by default the current time.
    :returns: The range's points.
    :raises ValueError: If the periodicity is unknown.
    """
    period, count = TokenUsageWindow.get(periodicity)
    budget_period = BudgetPeriod(period)
    now = now or timezone.now()
    start = add_periods(budget_period, period_start(budget_period, now), 1 - count)
    points: list[TokenUsagePoint] = []
    for _ in range(count):
        end = add_periods(budget_period, start, 1)
        actuals = get_actuals(resource_locator, start, min(end, now))
        points.append(
            TokenUsagePoint(
                period_start=start,
                records=actuals.records,
                prompt_tokens=actuals.prompt_tokens,
                completion_tokens=actuals.completion_tokens,
                total_tokens=actuals.total_tokens,
                total_cost=float(actuals.total_cost),
            )
        )
        start = end
    return TokenUsageSeries(periodicity=periodicity, period=period, points=points)


@cache_results(timeout=TOKEN_USAGE_CACHE_TIMEOUT)
def token_usage_series(resource_locator: str, periodicity: str) -> dict:
    """
    Return the JSON of :func:`build_token_usage_series` for a range that ends now, cached for five minutes.

    :param resource_locator: The record locator of the resource whose charges are counted.
    :param periodicity: The range's key. See :class:`TokenUsageWindow`.
    :returns: The JSON of a :class:`TokenUsageSeries`.
    :raises ValueError: If the periodicity is unknown. Errors aren't cached.
    """
    return build_token_usage_series(resource_locator, periodicity).model_dump(mode="json")


TOKEN_USAGE_API_MODELS = (TokenUsageSeries,)
"""The models whose JSON Schemas the Smarter api's OpenAPI document includes."""

__all__ = [
    "TOKEN_USAGE_API_MODELS",
    "TOKEN_USAGE_CACHE_TIMEOUT",
    "TokenUsagePeriod",
    "TokenUsagePoint",
    "TokenUsageSeries",
    "TokenUsageWindow",
    "build_token_usage_series",
    "token_usage_series",
]
