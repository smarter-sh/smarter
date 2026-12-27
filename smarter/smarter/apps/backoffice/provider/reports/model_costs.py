"""
The Model costs reports: what each model costs, over every Provider, and one model's usage.

- :func:`build_model_costs`: one row per Provider and model, the costliest first, with the range's periods and totals;
- :func:`build_model_detail`: one model's price, its periods and totals, and the accounts, users and sources (the
  LLMClients, Proxies and Guardrails) that used it.

Their rows are the Providers' charges, of which each model call has one, as a Provider's own report's are
(:mod:`smarter.apps.backoffice.provider.reports.usage`), so a model's calls are the same in both. A model is named as
its calls were charged: an LLMClient's calls by the model that it is configured with, a Proxy's by the one that the
provider answered, e.g. ``gpt-4o-mini-2024-07-18``. They aren't combined, so that each row has the calls of one price.

A call of a model without an LLM price has no cost, and budgets that measure cost don't see it: its row's
``unpriced_requests`` counts it. A price isn't applied to earlier calls, so a model may have a price now (``is_priced``)
and unpriced calls.

Who sees which calls is :func:`~smarter.apps.core.account.reports.scope.usage_scope`'s decision. A superuser's report
counts every charge that the Providers ever had, from :class:`~smarter.apps.core.account.models.AggregatedCharges` too,
which names no model: those calls are one unattributed row.
"""

from datetime import date
from decimal import Decimal
from typing import Optional

from django.db.models import Max, Q, QuerySet, Sum
from django.urls import reverse

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    ModelCostDetailQuery,
    ModelCostDetailReport,
    ModelCostRow,
    ModelCostsQuery,
    ModelCostsReport,
    ModelPrice,
    ProviderUsageTotals,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.pricing import priced_provider_name
from smarter.apps.core.account.models import (
    AggregatedCharges,
    Charge,
    ChargeTypes,
    LLMPrices,
    User,
    UserProfile,
)
from smarter.apps.core.account.models.llm_prices import priced_model
from smarter.apps.core.account.reports.charges import (
    charge_sums,
    locator_id,
    model_charges,
    resources_daily_totals,
    totals_of,
    visible_charges,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.lib.reports.periods import range_bounds, report_range, today_utc
from smarter.lib.reports.remainder import UNATTRIBUTED, with_unattributed
from smarter.lib.typing import SmarterDictType

from .usage import (
    TOTALS_FIELDS,
    costliest_rows,
    periods_of_charges,
    periods_of_days,
    report_accounts,
    report_sources,
    report_users,
    sum_periods,
    unpriced_by_day,
    with_siblings,
)

PROVIDER_PREFIX = "provider-"
"""How a Provider's record locator starts."""

PRICES_URL_NAME = "admin:account_llmprices_changelist"
"""The url name of the Django admin's list of LLM prices."""

MILLION = 1_000_000
"""The number of tokens that a price is for: LLM prices are in USD per million tokens."""


def prices_url(user: User) -> Optional[str]:
    """
    Where a user sets the LLM prices.

    :param user: The user.
    :returns: The url of the Django admin's LLM prices for a superuser, else None.
    """
    if not user.is_superuser:
        return None
    retval = reverse(PRICES_URL_NAME)
    return retval


def all_provider_charges(start: date, end: date) -> QuerySet[Charge]:
    """
    Every Provider's charges for model calls over a range of days, deleted Providers' too.

    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The charges, one per call.
    """
    first_time, after_last_time = range_bounds(start, end)
    retval = Charge.objects.filter(
        resource_locator__startswith=PROVIDER_PREFIX,
        charge_type=ChargeTypes.PROMPT_COMPLETION.value,
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    return retval


def provider_locators() -> list[str]:
    """
    Return the record locator of every Provider that was ever charged, including those since deleted.

    :returns: The locators, sorted.
    """
    retval: set[str] = set()
    for model_class in (Charge, AggregatedCharges):
        rows = model_class.objects.filter(resource_locator__startswith=PROVIDER_PREFIX)  # type: ignore[attr-defined]
        retval.update(rows.values_list("resource_locator", flat=True).distinct())
    return sorted(retval)


def providers_of(record_locators: set[str]) -> dict[str, Provider]:
    """
    The Providers that some record locators name.

    :param record_locators: The locators.
    :returns: Each locator's Provider. A deleted Provider's isn't in it.
    """
    ids: dict[int, str] = {}
    for record_locator in record_locators:
        provider_id = locator_id(Provider, record_locator)
        if provider_id is not None:
            ids[provider_id] = record_locator
    retval: dict[str, Provider] = {}
    for provider in Provider.objects.filter(pk__in=ids):
        retval[ids[provider.pk]] = provider
    return retval


def cost_per_million(cost: float, priced_tokens: int) -> Optional[float]:
    """
    The average cost of a million tokens.

    :param cost: The cost of the priced calls, in USD.
    :param priced_tokens: Their tokens.
    :returns: The cost, in USD, to 4 decimal places, or None without priced tokens.
    """
    if not priced_tokens:
        return None
    retval = round(cost * MILLION / priced_tokens, 4)
    return retval


def model_rows(charges: QuerySet[Charge], totals: ProviderUsageTotals) -> list[ModelCostRow]:
    """
    Each Provider's models, the costliest first, and the calls that no model can be named for.

    :param charges: The Providers' charges.
    :param totals: The report's totals, which the rows add up to.
    :returns: The rows.
    """
    sums = charge_sums()
    sums["priced_tokens"] = Sum("total_tokens", filter=Q(total_cost__gt=0))
    sums["last_called_at"] = Max("created_at")
    rows = charges.values("resource_locator", "model").annotate(**sums).order_by("resource_locator", "model")
    found: list[SmarterDictType] = [dict(row) for row in rows]
    providers = providers_of({row["resource_locator"] for row in found})
    retval: list[ModelCostRow] = []
    for row in found:
        provider = providers.get(row["resource_locator"])
        provider_id = None
        provider_name = ""
        is_priced = False
        if provider is not None:
            provider_id = provider.pk
            provider_name = provider.name
            priced_as = priced_provider_name(provider)
            is_priced = LLMPrices.is_priced(ChargeTypes.PROMPT_COMPLETION.value, priced_as, row["model"])
        row_totals = totals_of(row)
        entry = ModelCostRow(
            provider_id=provider_id,
            provider_name=provider_name,
            model=row["model"],
            cost_per_million=cost_per_million(row_totals["cost"], row["priced_tokens"] or 0),
            is_priced=is_priced,
            last_called_at=row["last_called_at"],
            **row_totals,
        )
        retval.append(entry)
    with_unattributed(
        retval,
        {},
        totals,
        TOTALS_FIELDS,
        lambda values: ModelCostRow(
            provider_id=None,
            provider_name="",
            model=UNATTRIBUTED,
            cost_per_million=None,
            is_priced=False,
            last_called_at=None,
            **values,
        ),
    )
    return costliest_rows(retval)


def build_model_costs(user_profile: UserProfile, query: ModelCostsQuery) -> ModelCostsReport:
    """
    What each model of every Provider cost, as a user may see it.

    :param user_profile: The signed-in user's profile.
    :param query: The report's granularity and range.
    :returns: The report.
    :raises UsageQueryError: if the range can't be reported.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    scope = usage_scope(user_profile)
    charges = all_provider_charges(start, end)
    if scope == "all":
        days = resources_daily_totals(provider_locators(), start, end)
        periods = periods_of_days(days, unpriced_by_day(charges), query.granularity, start, end)
    else:
        charges = visible_charges(with_siblings(charges), user_profile, scope)
        periods = periods_of_charges(charges, query.granularity, start, end)
    totals = sum_periods(periods)
    retval = ModelCostsReport(
        scope=scope,
        granularity=query.granularity,
        start=start,
        end=end,
        totals=totals,
        periods=periods,
        models=model_rows(charges, totals),
        prices_url=prices_url(user_profile.user),
    )
    return retval


def float_or_none(value: Optional[Decimal]) -> Optional[float]:
    """
    Return a price as a float, for the report's JSON.

    :param value: The price, or None if there is none.
    :returns: The price, or None.
    """
    if value is None:
        return None
    return float(value)


def model_price(provider: Provider, model: str) -> Optional[ModelPrice]:
    """
    A model's price now, which its next call is charged at.

    :param provider: Its Provider.
    :param model: The model's name, as its calls are charged.
    :returns: Its price, or its base model's if it is a dated release without its own, or None if neither has one.
    """
    charge_type = ChargeTypes.PROMPT_COMPLETION.value
    name = priced_model(charge_type, provider.name.lower(), model)
    row = LLMPrices.objects.filter(charge_type=charge_type, provider__iexact=provider.name, model=name).first()
    if row is None:
        return None
    retval = ModelPrice(
        model=row.model,
        price=float(row.price),
        input_price=float_or_none(row.input_price),
        output_price=float_or_none(row.output_price),
        source=row.source,  # type: ignore[arg-type]
        source_url=row.source_url,
        checked_at=row.checked_at,
    )
    return retval


def build_model_detail(
    user_profile: UserProfile, provider: Provider, query: ModelCostDetailQuery
) -> ModelCostDetailReport:
    """
    One model's usage, as a user may see it.

    :param user_profile: The signed-in user's profile.
    :param provider: The model's Provider, which the user may read.
    :param query: The report's model, granularity and range.
    :returns: The report. A model without calls that the user may see has zeros.
    :raises UsageQueryError: if the range can't be reported.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    scope = usage_scope(user_profile)
    first_time, after_last_time = range_bounds(start, end)
    charges = model_charges(provider.record_locator, first_time, after_last_time).filter(model=query.model)
    charges = visible_charges(with_siblings(charges), user_profile, scope)
    periods = periods_of_charges(charges, query.granularity, start, end)
    totals = sum_periods(periods)
    retval = ModelCostDetailReport(
        scope=scope,
        provider_id=provider.pk,
        provider_name=provider.name,
        model=query.model,
        granularity=query.granularity,
        start=start,
        end=end,
        price=model_price(provider, query.model),
        prices_url=prices_url(user_profile.user),
        totals=totals,
        periods=periods,
        accounts=report_accounts(charges, totals),
        users=report_users(charges, totals),
        sources=report_sources(charges, totals),
    )
    return retval


__all__ = [
    "all_provider_charges",
    "build_model_costs",
    "build_model_detail",
    "cost_per_million",
    "model_price",
    "model_rows",
    "prices_url",
    "provider_locators",
    "providers_of",
]
