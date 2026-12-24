"""
A resource's usage, from the charges of the requests that used it.

Every request that calls an LLM is charged once to each resource that it used, e.g. a Proxy's request to its Proxy,
its Provider, the caller, the caller's account and the Smarter API key that sent it: one
:class:`~smarter.apps.core.account.models.Charge` each, with the same tokens and cost. While the journal is on, the
request's charges share the key of its journal entry, ``journal_key``, so that the charge of one resource leads to
the others: who made the request, from which account, with which key, through which LLMClient or Proxy. Nothing
else is stored to report on a request.

:func:`annotate_siblings` adds those other resources' record locators to a resource's own charges, as columns that
can be filtered and grouped, and :func:`resolve_users`, :func:`resolve_accounts` and :func:`resolve_api_keys` turn
them into names. A charge of a request that wasn't journaled has no siblings, so its columns are null.

Charges without a journal key are deleted once they are aggregated (:func:`~smarter.apps.core.account.models.charge.aggregate_charges`),
and journaled ones as their journal entries are (:mod:`smarter.apps.core.journal.retention`). The totals of every charge,
over all time, are :func:`resource_daily_totals`'s, from :class:`~smarter.apps.core.account.models.AggregatedCharges` too.
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from django.apps import apps
from django.db.models import Count, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.expressions import BaseExpression

from smarter.apps.core.account.models import Account, Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.models.charge import get_daily_actuals
from smarter.lib.reports.contract import NO_API_KEY, UsageScope
from smarter.lib.reports.periods import UsageQueryError, range_bounds
from smarter.lib.typing import SmarterDictType

USER_PREFIX = "userprofile"
"""The record locator prefix of a user's charges: a :class:`~smarter.apps.core.account.models.UserProfile`'s."""
ACCOUNT_PREFIX = "account"
"""The record locator prefix of an account's charges."""
API_KEY_PREFIX = "smarterauthtoken"
"""The record locator prefix of a Smarter API key's charges.

The rest of the locator is the key's ``key_id``.
"""

USER_COLUMN = "user_locator"
"""The column of :func:`annotate_siblings` that holds the record locator of the request's user."""
ACCOUNT_COLUMN = "account_locator"
"""The column that holds the record locator of the request's account."""
API_KEY_COLUMN = "api_key_locator"
"""The column that holds the record locator of the request's Smarter API key, or null."""


def model_charges(resource_locator: str, first_time: datetime, after_last_time: datetime) -> QuerySet[Charge]:
    """
    A resource's charges for model calls, over a range of time.

    Only completion charges: a tool's or plugin's charge reports the tokens of the model call that used it again.

    :param resource_locator: The resource's record locator, e.g. a Provider's.
    :param first_time: The range's first moment.
    :param after_last_time: The moment after the range.
    :returns: The charges.
    """
    charges = Charge.objects.filter(
        resource_locator=resource_locator,
        charge_type=ChargeTypes.PROMPT_COMPLETION.value,
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    return charges


def sibling_locator(*prefixes: str) -> Subquery:
    """
    The record locator of the resource with one of these prefixes that the same request was charged to.

    :param prefixes: Record locator prefixes, without the hyphen, e.g. ``llmclient`` and ``proxy``.
    :returns: A subquery for ``annotate()``, null if the charge has no journal key or no such sibling.
    """
    condition = Q()
    for prefix in prefixes:
        condition |= Q(resource_locator__startswith=f"{prefix}-")
    siblings = Charge.objects.filter(condition, journal_key=OuterRef("journal_key"))
    siblings = siblings.exclude(resource_locator=OuterRef("resource_locator"))
    first_locator = siblings.values("resource_locator")[:1]
    return Subquery(first_locator)


def call_sibling_locator(*prefixes: str) -> Subquery:
    """
    The record locator of the resource with one of these prefixes that the same LLM call was charged to.

    A request may make several LLM calls, e.g. a guardrail's and the LLMClient's own, through different Providers.
    Each call is charged to every resource that it used, with the same model and tokens, so a sibling with the same
    journal key, model and tokens is one of the same call's: the Provider that answered it, or the Guardrail that
    made it. A tool's charge has the tokens of the LLM call that called the tool, so it finds that call's siblings.

    :param prefixes: Record locator prefixes, without the hyphen, e.g. ``provider``.
    :returns: A subquery for ``annotate()``, null if the charge has no journal key or no such sibling.
    """
    condition = Q()
    for prefix in prefixes:
        condition |= Q(resource_locator__startswith=f"{prefix}-")
    siblings = Charge.objects.filter(
        condition,
        journal_key=OuterRef("journal_key"),
        model=OuterRef("model"),
        prompt_tokens=OuterRef("prompt_tokens"),
        completion_tokens=OuterRef("completion_tokens"),
    )
    siblings = siblings.exclude(resource_locator=OuterRef("resource_locator"))
    first_locator = siblings.values("resource_locator")[:1]
    return Subquery(first_locator)


def resource_charges(
    resource_locators: list[str], charge_types: Iterable[str], first_time: datetime, after_last_time: datetime
) -> QuerySet[Charge]:
    """
    Some resources' charges of some types, over a range of time.

    :param resource_locators: The resources' record locators.
    :param charge_types: The charges' types, e.g. completion for an LLMClient's LLM calls, or tool for an MCPClient's
        calls.
    :param first_time: The range's first moment.
    :param after_last_time: The moment after the range.
    :returns: The charges.
    """
    charges = Charge.objects.filter(
        resource_locator__in=resource_locators,
        charge_type__in=list(charge_types),
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    return charges


def annotate_siblings(charges: QuerySet[Charge], **columns: BaseExpression) -> QuerySet[Charge]:
    """
    Add the record locators of the user, account and Smarter API key that each charge's request was charged to.

    :param charges: A resource's charges.
    :param columns: More columns, e.g. a :func:`sibling_locator` of the request's LLMClient or Proxy.
    :returns: The charges, with :data:`USER_COLUMN`, :data:`ACCOUNT_COLUMN`, :data:`API_KEY_COLUMN` and the others.
    """
    retval = charges.annotate(
        **{
            USER_COLUMN: sibling_locator(USER_PREFIX),
            ACCOUNT_COLUMN: sibling_locator(ACCOUNT_PREFIX),
            API_KEY_COLUMN: sibling_locator(API_KEY_PREFIX),
        },
        **columns,
    )
    return retval


def visible_charges(charges: QuerySet[Charge], user_profile: UserProfile, scope: UsageScope) -> QuerySet[Charge]:
    """
    The charges that a user may see.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: The charges.
    """
    if scope == "account":
        account_locator = user_profile.account.record_locator
        return charges.filter(**{ACCOUNT_COLUMN: account_locator})
    if scope == "own":
        return charges.filter(**{USER_COLUMN: user_profile.record_locator})
    return charges


def charges_of_user(charges: QuerySet[Charge], user: Optional[int]) -> QuerySet[Charge]:
    """
    Only the charges of one user.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param user: A user's profile id, or None for every charge.
    :returns: The charges; none if the user doesn't exist.
    """
    if user is None:
        return charges
    user_profile = UserProfile.objects.filter(pk=user).first()
    if user_profile is None:
        return charges.none()
    return charges.filter(**{USER_COLUMN: user_profile.record_locator})


def charges_of_api_key(charges: QuerySet[Charge], api_key: Optional[str]) -> QuerySet[Charge]:
    """
    Only the charges of one Smarter API key, or of no key.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param api_key: A key id, :data:`~smarter.lib.reports.contract.NO_API_KEY`, or None for every charge.
    :returns: The charges.
    :raises UsageQueryError: if the key id is not a UUID.
    """
    if api_key is None:
        return charges
    if api_key == NO_API_KEY:
        return charges.filter(**{f"{API_KEY_COLUMN}__isnull": True})
    locator = api_key_filter_locator(api_key)
    return charges.filter(**{API_KEY_COLUMN: locator})


def api_key_filter_locator(api_key: str) -> str:
    """
    The record locator of the key that an apiKey filter names.

    :param api_key: The filter: a key id.
    :returns: The key's record locator.
    :raises UsageQueryError: if the key id is not a UUID.
    """
    try:
        retval = api_key_locator(api_key)
    except ValueError as e:
        raise UsageQueryError(f"apiKey must be a key id, or '{NO_API_KEY}'.") from e
    return retval


def charge_sums() -> SmarterDictType:
    """
    The aggregates of a set of charges, one request per charge.

    The sums are not named after the charge's own fields, which a filter of another sum would then read as the sum.

    :returns: For ``aggregate()`` and ``annotate()``: requests, prompt_token_sum, completion_token_sum, token_sum,
        cost and unpriced_requests, the charges of tokens that had no price.
    """
    unpriced = Q(total_cost=0, total_tokens__gt=0)
    retval: SmarterDictType = {
        "requests": Count("id"),
        "prompt_token_sum": Sum("prompt_tokens"),
        "completion_token_sum": Sum("completion_tokens"),
        "token_sum": Sum("total_tokens"),
        "cost": Sum("total_cost"),
        "unpriced_requests": Count("id", filter=unpriced),
    }
    return retval


def grouped(charges: QuerySet[Charge], column: str) -> list[SmarterDictType]:
    """
    The sums of the charges of each value of a column, the costliest first.

    :param charges: The charges.
    :param column: The column, e.g. :data:`USER_COLUMN` or ``model``.
    :returns: One row per value, with the column and :func:`charge_sums`.
    """
    rows = charges.values(column).annotate(**charge_sums()).order_by("-cost", "-token_sum", column)
    retval = [dict(row) for row in rows]
    return retval


def totals_of(row: Mapping[str, object]) -> SmarterDictType:
    """
    The totals of a row of :func:`charge_sums`, with zero for a sum of no charges.

    :param row: The row.
    :returns: requests, prompt_tokens, completion_tokens, total_tokens, cost (a float, in USD) and
        unpriced_requests.
    """
    cost = row.get("cost") or Decimal("0")
    retval: SmarterDictType = {
        "requests": row.get("requests") or 0,
        "prompt_tokens": row.get("prompt_token_sum") or 0,
        "completion_tokens": row.get("completion_token_sum") or 0,
        "total_tokens": row.get("token_sum") or 0,
        "cost": float(cost),  # type: ignore[arg-type]
        "unpriced_requests": row.get("unpriced_requests") or 0,
    }
    return retval


@dataclass
class DayTotals:
    """A resource's usage on one day, from every charge, aggregated or not."""

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: Decimal = Decimal("0")


def resources_daily_totals(resource_locators: list[str], start: date, end: date) -> dict[date, DayTotals]:
    """
    Some resources' usage on each day of a range, added up, from every one of their charges, journaled or not.

    It counts what :func:`~smarter.apps.core.account.models.charge.get_daily_actuals` counts: the charges that are
    aggregated into :class:`~smarter.apps.core.account.models.AggregatedCharges`, which are kept for ever, and those
    that are not yet. So it includes the requests whose charges were deleted, which no breakdown can.

    :param resource_locators: The resources' record locators. A call that is charged to two of them counts twice.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage of each day that has some.
    """
    first_time, _ = range_bounds(start, end)
    retval: dict[date, DayTotals] = {}
    for actuals_by_day in get_daily_actuals(resource_locators, first_time).values():
        for day, actuals in actuals_by_day.items():
            if day > end:
                continue
            totals = retval.setdefault(day, DayTotals())
            totals.requests += actuals.records
            totals.prompt_tokens += actuals.prompt_tokens
            totals.completion_tokens += actuals.completion_tokens
            totals.total_tokens += actuals.total_tokens
            totals.cost += actuals.total_cost
    return retval


def resource_daily_totals(resource_locator: str, start: date, end: date) -> dict[date, DayTotals]:
    """
    A resource's usage on each day of a range, from every one of its charges: see :func:`resources_daily_totals`.

    :param resource_locator: The resource's record locator.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage of each day that has some.
    """
    retval = resources_daily_totals([resource_locator], start, end)
    return retval


def locator_id(model_class: type, record_locator: Optional[str]) -> Optional[int]:
    """
    The id of the row that a record locator names.

    :param model_class: The row's model, e.g. :class:`~smarter.apps.core.account.models.UserProfile`.
    :param record_locator: The locator, or None.
    :returns: The id, or None if there is no locator or it doesn't decode.
    """
    if not record_locator:
        return None
    prefix = model_class.__name__.lower()
    hashed_id = record_locator[len(prefix) + 1 :]
    retval = model_class.id_from_hashed_id(hashed_id)  # type: ignore[attr-defined]
    return retval


@dataclass
class ResolvedUser:
    """A user that a request was charged to."""

    user_profile_id: Optional[int]
    username: str
    user_id: Optional[int] = None


def resolve_users(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedUser]:
    """
    The users that some record locators name, in one query.

    :param record_locators: The locators of user profiles, or None.
    :returns: Each locator's user. A deleted user, or no locator, has a null id and no name.
    """
    ids_by_locator: dict[Optional[str], Optional[int]] = {}
    for record_locator in record_locators:
        ids_by_locator[record_locator] = locator_id(UserProfile, record_locator)
    ids = [profile_id for profile_id in ids_by_locator.values() if profile_id is not None]
    rows = UserProfile.objects.filter(id__in=ids).values("id", "user_id", "user__username")
    by_id: dict[int, SmarterDictType] = {}
    for row in rows:
        by_id[row["id"]] = dict(row)
    retval: dict[Optional[str], ResolvedUser] = {}
    for record_locator, profile_id in ids_by_locator.items():
        found = by_id.get(profile_id) if profile_id is not None else None
        if found is None:
            retval[record_locator] = ResolvedUser(user_profile_id=None, username="")
            continue
        retval[record_locator] = ResolvedUser(
            user_profile_id=profile_id, username=found["user__username"], user_id=found["user_id"]
        )
    return retval


@dataclass
class ResolvedAccount:
    """An account that a request was charged to."""

    account_id: Optional[int]
    account_number: str
    name: str


def resolve_accounts(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedAccount]:
    """
    The accounts that some record locators name, in one query.

    :param record_locators: The locators of accounts, or None.
    :returns: Each locator's account. A deleted account, or no locator, has a null id and no names.
    """
    ids_by_locator: dict[Optional[str], Optional[int]] = {}
    for record_locator in record_locators:
        ids_by_locator[record_locator] = locator_id(Account, record_locator)
    ids = [account_id for account_id in ids_by_locator.values() if account_id is not None]
    rows = Account.objects.filter(id__in=ids).values("id", "account_number", "company_name")
    by_id: dict[int, SmarterDictType] = {}
    for row in rows:
        by_id[row["id"]] = dict(row)
    retval: dict[Optional[str], ResolvedAccount] = {}
    for record_locator, account_id in ids_by_locator.items():
        found = by_id.get(account_id) if account_id is not None else None
        if found is None:
            retval[record_locator] = ResolvedAccount(account_id=None, account_number="", name="")
            continue
        retval[record_locator] = ResolvedAccount(
            account_id=account_id,
            account_number=found["account_number"] or "",
            name=found["company_name"] or "",
        )
    return retval


@dataclass
class ResolvedApiKey:
    """A Smarter API key that a request was charged to."""

    key_id: Optional[str]
    name: str


def api_key_id(record_locator: Optional[str]) -> Optional[str]:
    """
    The ``key_id`` of a Smarter API key's record locator.

    :param record_locator: The locator, or None.
    :returns: The key id, or None if there is no locator.
    """
    if not record_locator:
        return None
    retval = record_locator[len(API_KEY_PREFIX) + 1 :]
    return retval


def api_key_locator(key_id: str) -> str:
    """
    The record locator of the Smarter API key with this ``key_id``.

    :param key_id: The key id, a UUID.
    :returns: The locator.
    :raises ValueError: if the key id is not a UUID.
    """
    parsed = uuid.UUID(key_id)
    retval = f"{API_KEY_PREFIX}-{parsed}"
    return retval


def resolve_api_keys(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedApiKey]:
    """
    The Smarter API keys that some record locators name, in one query.

    :param record_locators: The locators of API keys, or None for the requests that no key sent.
    :returns: Each locator's key. No locator has a null key id and no name; a deleted key keeps its id.
    """
    key_ids_by_locator: dict[Optional[str], Optional[str]] = {}
    for record_locator in record_locators:
        key_ids_by_locator[record_locator] = api_key_id(record_locator)
    key_ids = [key_id for key_id in key_ids_by_locator.values() if key_id is not None]
    # the drf app's token model, which is built on this app, so it is looked up by name.
    smarter_auth_token_model = apps.get_model("drf", "SmarterAuthToken")
    rows = smarter_auth_token_model.objects.filter(key_id__in=key_ids).values("key_id", "name")
    names: dict[str, str] = {}
    for row in rows:
        names[str(row["key_id"])] = row["name"] or ""
    retval: dict[Optional[str], ResolvedApiKey] = {}
    for record_locator, key_id in key_ids_by_locator.items():
        if key_id is None:
            retval[record_locator] = ResolvedApiKey(key_id=None, name="")
            continue
        retval[record_locator] = ResolvedApiKey(key_id=key_id, name=names.get(key_id, ""))
    return retval


__all__ = [
    "ACCOUNT_COLUMN",
    "ACCOUNT_PREFIX",
    "API_KEY_COLUMN",
    "API_KEY_PREFIX",
    "USER_COLUMN",
    "USER_PREFIX",
    "DayTotals",
    "ResolvedAccount",
    "ResolvedApiKey",
    "ResolvedUser",
    "annotate_siblings",
    "call_sibling_locator",
    "api_key_filter_locator",
    "api_key_id",
    "api_key_locator",
    "charge_sums",
    "charges_of_api_key",
    "charges_of_user",
    "grouped",
    "locator_id",
    "model_charges",
    "resolve_accounts",
    "resolve_api_keys",
    "resolve_users",
    "resource_charges",
    "resource_daily_totals",
    "resources_daily_totals",
    "sibling_locator",
    "totals_of",
    "visible_charges",
]
