"""
A Provider's usage reports: every call that Smarter made to it, its tokens and cost, per day, week, month or year.

They are built from charges (:mod:`smarter.apps.core.account.reports.charges`). Every model call that an LLMClient makes,
every request that a Proxy forwards, and every guardrail's own LLM call, is charged to its Provider, and to the
user, account, Smarter API key and LLMClient, Proxy or Guardrail that made it, with the key of the request's journal
entry. The Provider's charges are the report's rows; their siblings say who made each call. One report answers each
of the Reports tab's questions:

- the trend over time, and its detail, one row per period: :attr:`ProviderUsageReport.periods`;
- the same for one user, or one Smarter API key: the ``user`` and ``api_key`` filters;
- who used the Provider, through which LLMClient, Proxy or Guardrail, with which key and model, and how much: the
  report's ``users``, ``api_keys``, ``accounts``, ``models`` and ``sources``;
- for a superuser, what the provider itself billed, and how much of it Smarter didn't record: ``billing``
  (:mod:`smarter.apps.backoffice.provider.billing`).

A superuser's report, unfiltered, counts every charge that the Provider ever had, from
:class:`~smarter.apps.core.account.models.AggregatedCharges` too, as budgets do: calls made while the journal was off, and
calls older than the journal's lifespan, are in its totals and periods, though no breakdown can name who made them.
Every other report, and every breakdown, counts the journaled calls whose charges are kept.

A user sees the calls of their own account only, unless they are a superuser, and only their own calls, unless they
administer the account (:func:`~smarter.apps.core.account.reports.scope.usage_scope`). Built-in Providers are shared with every
account, so no account ever sees another account's users. Periods are in UTC: :mod:`smarter.lib.reports.periods`.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional, TypeVar

from django.db.models import CharField, QuerySet
from django.db.models.functions import Coalesce

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    CallSource,
    ProviderUsageAccount,
    ProviderUsageApiKey,
    ProviderUsageLlmModel,
    ProviderUsagePeriod,
    ProviderUsageQuery,
    ProviderUsageReport,
    ProviderUsageSource,
    ProviderUsageTotals,
    ProviderUsageUser,
)
from smarter.apps.backoffice.provider.billing import read_billing
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import Charge, UserProfile
from smarter.apps.core.account.reports.charges import (
    ACCOUNT_COLUMN,
    API_KEY_COLUMN,
    USER_COLUMN,
    DayTotals,
    annotate_siblings,
    charge_sums,
    charges_of_api_key,
    charges_of_user,
    grouped,
    locator_id,
    model_charges,
    resolve_accounts,
    resolve_api_keys,
    resolve_users,
    resource_daily_totals,
    sibling_locator,
    totals_of,
    visible_charges,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.reports.contract import Granularity
from smarter.lib.reports.periods import (
    TRUNCATE,
    as_date,
    next_period_start,
    period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)
from smarter.lib.reports.remainder import UNATTRIBUTED, with_unattributed
from smarter.lib.typing import SmarterDictType

SOURCE_COLUMN = "source_locator"
"""The column that holds the record locator of the LLMClient, Proxy or Guardrail that made the call."""

SOURCE_MODELS: dict[CallSource, type] = {"llmclient": LLMClient, "proxy": Proxy, "guardrail": Guardrail}
"""The model of each kind of source, whose lower-cased name is its record locator prefix."""

UNATTRIBUTED_USERNAME = UNATTRIBUTED
"""The username of the entry of ``users`` for the calls that no user can be named for: see :func:`report_users`."""

TOTALS_FIELDS = ("requests", "prompt_tokens", "completion_tokens", "total_tokens", "cost", "unpriced_requests")
"""Every field of :class:`~smarter.apps.backoffice.provider.api.web.reports.usage_contract.ProviderUsageTotals`.

Each call is one
request, of one user, key, account, model and source, so every breakdown's rows add up to the totals in all of them.
"""

Row = TypeVar("Row", bound=ProviderUsageTotals)


def provider_charges(provider: Provider, start: date, end: date) -> QuerySet[Charge]:
    """
    The Provider's charges for model calls over a range of days, with the resources that each call was charged to.

    :param provider: The Provider.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The charges, with the columns of :func:`~smarter.apps.core.account.reports.charges.annotate_siblings` and
        :data:`SOURCE_COLUMN`.
    """
    first_time, after_last_time = range_bounds(start, end)
    charges = model_charges(provider.record_locator, first_time, after_last_time)
    retval = with_siblings(charges)
    return retval


def with_siblings(charges: QuerySet[Charge]) -> QuerySet[Charge]:
    """
    Providers' charges, with the other resources that each call was charged to.

    :param charges: Providers' charges for model calls.
    :returns: The charges, with the columns of :func:`~smarter.apps.core.account.reports.charges.annotate_siblings` and
        :data:`SOURCE_COLUMN`.
    """
    # a guardrail's call is charged to its LLMClient or Proxy too, and is the Guardrail's.
    source = Coalesce(sibling_locator("guardrail"), sibling_locator("llmclient", "proxy"), output_field=CharField())
    retval = annotate_siblings(charges, **{SOURCE_COLUMN: source})
    return retval


def periods_of_charges(
    charges: QuerySet[Charge], granularity: Granularity, start: date, end: date
) -> list[ProviderUsagePeriod]:
    """
    The usage of each period of a range, oldest first, from charges, with zeros for the periods that have none.

    :param charges: The charges of the range.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: One period for each period that the range touches.
    """
    truncate = TRUNCATE[granularity]
    rows = charges.annotate(period=truncate("created_at")).values("period").annotate(**charge_sums())
    by_start: dict[date, SmarterDictType] = {}
    for row in rows:
        by_start[as_date(row["period"])] = totals_of(row)
    retval: list[ProviderUsagePeriod] = []
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        totals = by_start.get(first_day, {})
        retval.append(ProviderUsagePeriod(start=first_day, end=last_day, **totals))
    return retval


def periods_of_days(
    days: dict[date, DayTotals],
    unpriced: dict[date, int],
    granularity: Granularity,
    start: date,
    end: date,
) -> list[ProviderUsagePeriod]:
    """
    The usage of each period of a range, oldest first, from daily totals, with zeros for the periods that have none.

    :param days: The usage of each day, from :func:`~smarter.apps.core.account.reports.charges.resource_daily_totals`.
    :param unpriced: The unpriced requests of each day, from the charges that are kept.
    :param granularity: The length of the periods.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: One period for each period that the range touches.
    """
    by_start: dict[date, ProviderUsagePeriod] = {}
    for first_day in period_starts(granularity, start, end):
        last_day = next_period_start(granularity, first_day) - timedelta(days=1)
        by_start[first_day] = ProviderUsagePeriod(start=first_day, end=last_day)
    for day, totals in days.items():
        period = by_start.get(period_start(granularity, day))
        if period is None:
            continue
        period.requests += totals.requests
        period.prompt_tokens += totals.prompt_tokens
        period.completion_tokens += totals.completion_tokens
        period.total_tokens += totals.total_tokens
        period.cost += float(totals.cost)
    for day, count in unpriced.items():
        period = by_start.get(period_start(granularity, day))
        if period is not None:
            period.unpriced_requests += count
    retval = list(by_start.values())
    return retval


def unpriced_by_day(charges: QuerySet[Charge]) -> dict[date, int]:
    """
    The requests of each day whose tokens had no price.

    :param charges: The charges.
    :returns: The count of each day that has some.
    """
    rows = charges.annotate(period=TRUNCATE["day"]("created_at")).values("period").annotate(**charge_sums())
    retval: dict[date, int] = {}
    for row in rows:
        sums: SmarterDictType = dict(row)
        count = sums["unpriced_requests"] or 0
        if count:
            retval[as_date(sums["period"])] = count
    return retval


def sum_periods(periods: list[ProviderUsagePeriod]) -> ProviderUsageTotals:
    """
    The totals of a range's periods.

    :param periods: The periods.
    :returns: Their sums.
    """
    retval = ProviderUsageTotals()
    for period in periods:
        retval.requests += period.requests
        retval.prompt_tokens += period.prompt_tokens
        retval.completion_tokens += period.completion_tokens
        retval.total_tokens += period.total_tokens
        retval.cost += period.cost
        retval.unpriced_requests += period.unpriced_requests
    return retval


def costliest_rows(rows: list[Row]) -> list[Row]:
    """
    Breakdown rows, the costliest first, then the most tokens, as :func:`grouped` sorts them.

    :param rows: The rows, in :func:`grouped`'s order, which breaks ties.
    :returns: The rows, sorted.
    """
    retval = sorted(rows, key=lambda row: (-row.cost, -row.total_tokens))
    return retval


def report_users(charges: QuerySet[Charge], totals: Optional[ProviderUsageTotals] = None) -> list[ProviderUsageUser]:
    """
    Each user's usage, the costliest first, and the usage that no user can be named for.

    The calls of unjournaled requests have no user. Their charges are deleted once they are aggregated, so a whole
    report's totals, which count every charge (:func:`resource_daily_totals`), can be more than its users' sums: the
    difference is unattributed too. The unattributed calls are one entry, with a null id and the username
    :data:`UNATTRIBUTED_USERNAME`, so that the entries always add up to the totals.

    :param charges: The charges.
    :param totals: The report's totals; None when the users aren't meant to add up to them: a report of one user.
    :returns: One entry per user, and one for the unattributed calls, if there are any. The calls of deleted users
        are one entry, with a null id and an empty username.
    """
    rows = grouped(charges, USER_COLUMN)
    users = resolve_users(row[USER_COLUMN] for row in rows)
    retval: list[ProviderUsageUser] = []
    unattributed: SmarterDictType = {}
    for row in rows:
        row_totals = totals_of(row)
        if row[USER_COLUMN] is None:
            unattributed = row_totals
            continue
        user = users[row[USER_COLUMN]]
        entry = ProviderUsageUser(user_profile_id=user.user_profile_id, username=user.username, **row_totals)
        retval.append(entry)
    with_unattributed(
        retval,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ProviderUsageUser(user_profile_id=None, username=UNATTRIBUTED_USERNAME, **values),
    )
    return costliest_rows(retval)


def report_api_keys(
    charges: QuerySet[Charge], totals: Optional[ProviderUsageTotals] = None
) -> list[ProviderUsageApiKey]:
    """
    Each Smarter API key's usage, the costliest first.

    The calls without a key, and the part of the totals that no key can be named for, are one entry, with a null key
    id and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges.
    :param totals: The report's totals; None when the keys aren't meant to add up to them: a report of one key.
    :returns: One entry per key, and one for the unattributed calls, if there are any.
    """
    rows = grouped(charges, API_KEY_COLUMN)
    api_keys = resolve_api_keys(row[API_KEY_COLUMN] for row in rows)
    retval: list[ProviderUsageApiKey] = []
    unattributed: SmarterDictType = {}
    for row in rows:
        api_key = api_keys[row[API_KEY_COLUMN]]
        if api_key.key_id is None:
            unattributed = totals_of(row)
            continue
        retval.append(ProviderUsageApiKey(key_id=api_key.key_id, name=api_key.name, **totals_of(row)))
    with_unattributed(
        retval,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ProviderUsageApiKey(key_id=None, name=UNATTRIBUTED, **values),
    )
    return costliest_rows(retval)


def report_accounts(
    charges: QuerySet[Charge], totals: Optional[ProviderUsageTotals] = None
) -> list[ProviderUsageAccount]:
    """
    Each account's usage, the costliest first.

    The calls without an account, those of deleted accounts, and the part of the totals that no account can be named
    for, are one entry, with a null account id, no account number and the name
    :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges.
    :param totals: The report's totals; None to leave out the calls that the charges don't count.
    :returns: One entry per account, and one for the unattributed calls, if there are any.
    """
    rows = grouped(charges, ACCOUNT_COLUMN)
    accounts = resolve_accounts(row[ACCOUNT_COLUMN] for row in rows)
    retval: list[ProviderUsageAccount] = []
    unattributed: SmarterDictType = {}
    for row in rows:
        account = accounts[row[ACCOUNT_COLUMN]]
        if account.account_id is None:
            for name, value in totals_of(row).items():
                unattributed[name] = unattributed.get(name, 0) + value
            continue
        entry = ProviderUsageAccount(
            account_id=account.account_id,
            account_number=account.account_number,
            name=account.name,
            **totals_of(row),
        )
        retval.append(entry)
    with_unattributed(
        retval,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ProviderUsageAccount(account_id=None, account_number="", name=UNATTRIBUTED, **values),
    )
    return costliest_rows(retval)


def report_models(
    charges: QuerySet[Charge], totals: Optional[ProviderUsageTotals] = None
) -> list[ProviderUsageLlmModel]:
    """
    Each LLM model's usage, the costliest first.

    The part of the totals that no model can be named for, the calls of charges deleted once they were aggregated, is
    one entry, with the model :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges.
    :param totals: The report's totals; None to leave out the calls that the charges don't count.
    :returns: One entry per model, and one for the unattributed calls, if there are any.
    """
    rows = grouped(charges, "model")
    retval: list[ProviderUsageLlmModel] = []
    for row in rows:
        retval.append(ProviderUsageLlmModel(model=row["model"], **totals_of(row)))
    with_unattributed(
        retval, {}, totals, TOTALS_FIELDS, lambda values: ProviderUsageLlmModel(model=UNATTRIBUTED, **values)
    )
    return costliest_rows(retval)


def source_of(record_locator: str) -> tuple[Optional[CallSource], Optional[int]]:
    """
    The kind and id of the LLMClient, Proxy or Guardrail that a record locator names.

    :param record_locator: The locator.
    :returns: Its kind and id, or None and None if it names none of them.
    """
    for source, model_class in SOURCE_MODELS.items():
        if record_locator.startswith(f"{source}-"):
            return source, locator_id(model_class, record_locator)
    return None, None


def source_names(record_locators: list[str]) -> dict[str, tuple[CallSource, str]]:
    """
    The kind and name of the LLMClients, Proxies and Guardrails that some record locators name, in a query per kind.

    :param record_locators: The locators.
    :returns: Each locator's kind and name; the name is empty if the source was deleted.
    """
    ids: dict[CallSource, list[int]] = {}
    kinds: dict[str, tuple[CallSource, Optional[int]]] = {}
    for record_locator in record_locators:
        source, source_id = source_of(record_locator)
        if source is None:
            continue
        kinds[record_locator] = (source, source_id)
        if source_id is not None:
            ids.setdefault(source, []).append(source_id)
    names: dict[tuple[CallSource, int], str] = {}
    for source, source_ids in ids.items():
        model_class = SOURCE_MODELS[source]
        rows = model_class.objects.filter(id__in=source_ids).values("id", "name")  # type: ignore[attr-defined]
        for row in rows:
            names[(source, row["id"])] = row["name"]
    retval: dict[str, tuple[CallSource, str]] = {}
    for record_locator, (source, source_id) in kinds.items():
        name = ""
        if source_id is not None:
            name = names.get((source, source_id), "")
        retval[record_locator] = (source, name)
    return retval


def report_sources(
    charges: QuerySet[Charge], totals: Optional[ProviderUsageTotals] = None
) -> list[ProviderUsageSource]:
    """
    The usage of each LLMClient, Proxy and Guardrail that called the Provider, the costliest first.

    The calls whose source is unknown, those of unjournaled requests, and the part of the totals that no source can
    be named for, are one entry, with a null source and the name :data:`~smarter.lib.reports.remainder.UNATTRIBUTED`.

    :param charges: The charges.
    :param totals: The report's totals; None to leave out the calls that the charges don't count.
    :returns: One entry per source, and one for the unattributed calls, if there are any.
    """
    rows = grouped(charges, SOURCE_COLUMN)
    locators = [row[SOURCE_COLUMN] for row in rows if row[SOURCE_COLUMN]]
    sources = source_names(locators)
    retval: list[ProviderUsageSource] = []
    unattributed: SmarterDictType = {}
    for row in rows:
        record_locator = row[SOURCE_COLUMN]
        if record_locator not in sources:
            for name, value in totals_of(row).items():
                unattributed[name] = unattributed.get(name, 0) + value
            continue
        source, name = sources[record_locator]
        retval.append(ProviderUsageSource(source=source, name=name, **totals_of(row)))
    with_unattributed(
        retval,
        unattributed,
        totals,
        TOTALS_FIELDS,
        lambda values: ProviderUsageSource(source=None, name=UNATTRIBUTED, **values),
    )
    return costliest_rows(retval)


def recorded_cost(provider: Provider, start: date, end: date) -> Decimal:
    """
    The cost of every call that Smarter recorded to a Provider over a range, for every account and user.

    It counts every charge, aggregated or not, journaled or not.

    :param provider: The Provider.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The cost, in USD.
    """
    days = resource_daily_totals(provider.record_locator, start, end)
    retval = Decimal("0")
    for totals in days.values():
        retval += totals.cost
    return retval


def build_report(provider: Provider, user_profile: UserProfile, query: ProviderUsageQuery) -> ProviderUsageReport:
    """
    A Provider's usage report, as a user may see it.

    :param provider: The Provider.
    :param user_profile: The user's profile.
    :param query: The report's granularity, range and filters.
    :returns: The report. Its billing is read only for a superuser.
    :raises UsageQueryError: if the query can't be answered.
    """
    start, end = report_range(query.granularity, query.start, query.end, today_utc())
    scope = usage_scope(user_profile)
    charges = provider_charges(provider, start, end)
    charges = visible_charges(charges, user_profile, scope)
    by_user = charges_of_user(charges, query.user)
    by_key = charges_of_api_key(charges, query.api_key)
    filtered = charges_of_api_key(by_user, query.api_key)
    is_whole = scope == "all" and query.user is None and query.api_key is None
    if is_whole:
        days = resource_daily_totals(provider.record_locator, start, end)
        periods = periods_of_days(days, unpriced_by_day(filtered), query.granularity, start, end)
    else:
        periods = periods_of_charges(filtered, query.granularity, start, end)
    billing = None
    if scope == "all":
        billing = read_billing(provider, start, end, recorded_cost(provider, start, end))
    totals = sum_periods(periods)
    # a whole report's totals count every charge, aggregated or not; its breakdowns, the charges that are kept. Each
    # breakdown that the filters don't narrow names the rest as unattributed, so that it adds up to the totals.
    users_totals = totals if query.user is None else None
    api_keys_totals = totals if query.api_key is None else None
    report = ProviderUsageReport(
        provider_id=provider.pk,
        provider_name=provider.name,
        granularity=query.granularity,
        start=start,
        end=end,
        user=query.user,
        api_key=query.api_key,
        scope=scope,
        totals=totals,
        periods=periods,
        users=report_users(by_key, users_totals),
        api_keys=report_api_keys(by_user, api_keys_totals),
        accounts=report_accounts(filtered, totals),
        models=report_models(filtered, totals),
        sources=report_sources(filtered, totals),
        billing=billing,
    )
    return report


__all__ = [
    "SOURCE_COLUMN",
    "SOURCE_MODELS",
    "UNATTRIBUTED_USERNAME",
    "build_report",
    "periods_of_charges",
    "periods_of_days",
    "provider_charges",
    "recorded_cost",
    "TOTALS_FIELDS",
    "costliest_rows",
    "report_accounts",
    "report_api_keys",
    "report_models",
    "report_sources",
    "report_users",
    "source_names",
    "source_of",
    "sum_periods",
    "unpriced_by_day",
    "with_siblings",
]
