"""
Charges in reports: how a report finds what a resource used, and on whose behalf.

Every LLM call is charged to each resource that it used, as one :class:`~smarter.apps.core.account.models.Charge` each,
with the same tokens and cost. For example, a request to a Proxy creates a charge for the Proxy, its Provider, the
caller, the caller's account, and the Smarter API key that sent the request. A charge names only its own resource, so on
its own it can't tell a Proxy's owner who sent the request.

While the journal is enabled, all charges of a request have the key of its journal entry, ``journal_key``. This module
calls them siblings. From the charge of one resource, a report can find its siblings, and with them the user, the
account, the API key and the other resources that took part in the request. Smarter stores nothing else in order to
report on a request.

**What it provides**

- **A resource's charges**: :func:`model_charges` and :func:`resource_charges`.
- **The siblings of each charge**, as columns that a query can filter and group by: :func:`annotate_siblings` adds the
  user, the account and the API key, and :func:`sibling_locator` and :func:`call_sibling_locator` find any other kind of
  resource.
- **Filters**: :func:`visible_charges` applies the reader's scope, and :func:`charges_of_user` and
  :func:`charges_of_api_key` select one user or key.
- **Sums**: :func:`charge_sums`, :func:`grouped` and :func:`totals_of`.
- **Totals by day**: :func:`resource_daily_totals` and :func:`resources_daily_totals`, which also include charges that
  were deleted after they were aggregated.
- **Names**: :func:`resolve_users`, :func:`resolve_accounts` and :func:`resolve_api_keys` convert record locators into
  names, in one query each.

**How it works**

For example, a report lists who used a Proxy in a month, and what each person's requests cost:

.. code-block:: python

   first_time, after_last_time = range_bounds(date(2033, 5, 1), date(2033, 5, 31))
   charges = model_charges(proxy.record_locator, first_time, after_last_time)

   # each charge of the Proxy now has the record locator of the user that the same request was charged to.
   charges = annotate_siblings(charges)

   # one row for each user, the highest cost first.
   rows = grouped(charges, USER_COLUMN)
   users = resolve_users(row[USER_COLUMN] for row in rows)
   for row in rows:
       print(users[row[USER_COLUMN]].username, totals_of(row)["cost"])

**Limits**

- A request that wasn't journaled has charges without a ``journal_key``. They have no siblings, so their columns are
  null.
- Charges are not kept permanently. :func:`~smarter.apps.core.account.models.charge.aggregate_charges` adds them to
  :class:`~smarter.apps.core.account.models.AggregatedCharges`, and then deletes those without a ``journal_key``. Those
  with one are deleted together with their journal entries (:mod:`smarter.apps.core.journal.retention`). Only the totals
  by day cover all time.
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from django.db.models import Count, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.expressions import BaseExpression
from smarter_types import SAMKinds

from smarter.apps.core.account.models import Account, Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.models.charge import get_daily_actuals
from smarter.apps.core.platform.sam import registry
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
    Return a resource's charges for LLM calls within a period of time.

    The result contains only completion charges. The charge of a tool or a plugin repeats the tokens of the LLM call
    that used it, and would count them twice.

    :param resource_locator: The resource's record locator, such as a Provider's.
    :param first_time: The start of the period, inclusive.
    :param after_last_time: The end of the period, exclusive.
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
    Return a subquery for the record locator of another resource that the same request was charged to.

    :param prefixes: The record locator prefixes of the kinds of resource to find, without the hyphen, such as
        ``llmclient`` and ``proxy``.
    :returns: A subquery for ``annotate()``. Its value is null if the charge has no journal key, or the request was not
        charged to a resource of these kinds.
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
    Return a subquery for the record locator of another resource that the same LLM call was charged to.

    One request may make several LLM calls, through different Providers. For example, a Guardrail's check and the
    LLMClient's own call are part of the same request. Each call is charged to every resource that it used, with the
    same model and tokens, so a sibling with the same journal key, model and tokens belongs to the same call. It is, for
    example, the Provider that answered the call, or the Guardrail that made it.

    The charge of a tool has the tokens of the LLM call that called the tool, so the subquery finds the siblings of that
    call.

    :param prefixes: The record locator prefixes of the kinds of resource to find, without the hyphen, such as
        ``provider``.
    :returns: A subquery for ``annotate()``. Its value is null if the charge has no journal key, or has no such sibling.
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
    Return the charges of the given types to one or more resources, within a period of time.

    :param resource_locators: The resources' record locators.
    :param charge_types: The types of charge, such as ``completion`` charges for an LLMClient's LLM calls, or ``tool``
        charges for the calls of an MCPClient.
    :param first_time: The start of the period, inclusive.
    :param after_last_time: The end of the period, exclusive.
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
    Annotate charges with the record locators of the user, account and Smarter API key of the same request.

    :param charges: The charges of a resource.
    :param columns: Additional annotations, such as a :func:`sibling_locator` for the request's LLMClient or Proxy.
    :returns: The charges, with the columns :data:`USER_COLUMN`, :data:`ACCOUNT_COLUMN` and :data:`API_KEY_COLUMN`, and
        the additional ones.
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
    Restrict charges to those that a user may see.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param user_profile: The user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: The charges of the user's account for the scope ``account``, those of the user for ``own``, or all of them
        for ``all``.
    """
    if scope == "account":
        account_locator = user_profile.account.record_locator
        return charges.filter(**{ACCOUNT_COLUMN: account_locator})
    if scope == "own":
        return charges.filter(**{USER_COLUMN: user_profile.record_locator})
    return charges


def charges_of_user(charges: QuerySet[Charge], user: Optional[int]) -> QuerySet[Charge]:
    """
    Restrict charges to those of one user.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param user: The id of the user's profile, or None for the charges of every user.
    :returns: The charges. The result is empty if the profile does not exist.
    """
    if user is None:
        return charges
    user_profile = UserProfile.objects.filter(pk=user).first()
    if user_profile is None:
        return charges.none()
    return charges.filter(**{USER_COLUMN: user_profile.record_locator})


def charges_of_api_key(charges: QuerySet[Charge], api_key: Optional[str]) -> QuerySet[Charge]:
    """
    Restrict charges to the requests that one Smarter API key sent, or that were sent without a key.

    :param charges: Charges with the columns of :func:`annotate_siblings`.
    :param api_key: The ``key_id`` of the API key, :data:`~smarter.lib.reports.contract.NO_API_KEY` for the requests
        without a key, or None for every charge.
    :returns: The charges.
    :raises UsageQueryError: If ``api_key`` is not a valid UUID.
    """
    if api_key is None:
        return charges
    if api_key == NO_API_KEY:
        return charges.filter(**{f"{API_KEY_COLUMN}__isnull": True})
    locator = api_key_filter_locator(api_key)
    return charges.filter(**{API_KEY_COLUMN: locator})


def api_key_filter_locator(api_key: str) -> str:
    """
    Return the record locator of the API key that a report's ``apiKey`` filter names.

    :param api_key: The value of the filter: the ``key_id`` of an API key.
    :returns: The key's record locator.
    :raises UsageQueryError: If the value is not a valid UUID.
    """
    try:
        retval = api_key_locator(api_key)
    except ValueError as e:
        raise UsageQueryError(f"apiKey must be a key id, or '{NO_API_KEY}'.") from e
    return retval


def charge_sums() -> SmarterDictType:
    """
    Return the aggregates that sum a set of charges, counting each charge as one request.

    The sums have different names than the fields of :class:`~smarter.apps.core.account.models.Charge`. If they had the
    same names, Django would interpret a field name in the filter of another aggregate as the sum.

    :returns: The keyword arguments for ``aggregate()`` or ``annotate()``: ``requests``, ``prompt_token_sum``,
        ``completion_token_sum``, ``token_sum``, ``cost``, and ``unpriced_requests``, which counts the charges that have
        tokens but no cost.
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
    Group charges by the values of a column, and sum each group.

    :param charges: The charges.
    :param column: The column, such as :data:`USER_COLUMN` or ``model``.
    :returns: One row for each value, with the column and :func:`charge_sums`, the highest cost first.
    """
    rows = charges.values(column).annotate(**charge_sums()).order_by("-cost", "-token_sum", column)
    retval = [dict(row) for row in rows]
    return retval


def totals_of(row: Mapping[str, object]) -> SmarterDictType:
    """
    Convert a row of :func:`charge_sums` into report totals, with zero for the sum of an empty set.

    :param row: The row.
    :returns: ``requests``, ``prompt_tokens``, ``completion_tokens``, ``total_tokens``, ``cost``, in USD as a float, and
        ``unpriced_requests``.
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
    """
    The usage of one or more resources on one day.

    :func:`resources_daily_totals` creates one ``DayTotals`` for each day that has usage, and the usage reports add the
    days up into weeks, months or years. The totals include every charge, whether or not it has been aggregated, so they
    can exceed the sum of a report's breakdowns, which can only include the charges that still exist.

    ``requests`` counts charges. A request that made several LLM calls therefore counts several times. ``cost`` is in
    USD.
    """

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: Decimal = Decimal("0")


def resources_daily_totals(resource_locators: list[str], start: date, end: date) -> dict[date, DayTotals]:
    """
    Return the combined usage of one or more resources on each day of a range, from every charge.

    :func:`~smarter.apps.core.account.models.charge.get_daily_actuals` provides the figures. They include the charges
    that have been aggregated into :class:`~smarter.apps.core.account.models.AggregatedCharges`, which are kept
    permanently, and those that have not been aggregated yet. The result therefore covers the requests whose charges
    were deleted, which no breakdown can include.

    :param resource_locators: The resources' record locators. A call that was charged to two of them is counted twice.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage of each day that has any.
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
    Return the usage of one resource on each day of a range, from every charge, as :func:`resources_daily_totals` does.

    :param resource_locator: The resource's record locator.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: The usage of each day that has any.
    """
    retval = resources_daily_totals([resource_locator], start, end)
    return retval


def locator_id(model_class: type, record_locator: Optional[str]) -> Optional[int]:
    """
    Return the id of the database row that a record locator identifies.

    :param model_class: The row's model, such as :class:`~smarter.apps.core.account.models.UserProfile`.
    :param record_locator: The record locator, or None.
    :returns: The id, or None if there is no record locator or it cannot be decoded. The row may no longer exist.
    """
    if not record_locator:
        return None
    prefix = model_class.__name__.lower()
    hashed_id = record_locator[len(prefix) + 1 :]
    retval = model_class.id_from_hashed_id(hashed_id)  # type: ignore[attr-defined]
    return retval


@dataclass
class ResolvedUser:
    """
    The user that a record locator in a charge identifies.

    :func:`resolve_users` creates one ``ResolvedUser`` for each record locator that it receives, so a report can always
    look up the user of a charge. If the user was deleted, or the charge has no user, ``user_profile_id`` and
    ``user_id`` are None and ``username`` is empty.

    ``user_profile_id`` identifies the user's membership of one account, and ``user_id`` identifies the user across all
    of their accounts.
    """

    user_profile_id: Optional[int]
    username: str
    user_id: Optional[int] = None


def resolve_users(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedUser]:
    """
    Return the users that record locators identify, in one query.

    :param record_locators: The record locators of user profiles. None is allowed, for a charge without a user.
    :returns: The user for each record locator, including those whose user does not exist.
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
    """
    The account that a record locator in a charge identifies.

    An account can stand for a company, a functional area, a section of a course, or any other organizational unit. A
    report shows it by its name and number, but a charge contains only its record locator, so the reports have to look
    it up. :func:`resolve_accounts` creates one ``ResolvedAccount`` for each record locator that it receives.

    **Fields**

    - ``account_id``: the account's primary key, or None if the account was deleted or the charge has no account.
    - ``account_number``: the number that identifies the account to people, e.g. ``1234-5678-9012``. Empty if
      ``account_id`` is None.
    - ``name``: the account's company name, which need not be that of a company. Empty if ``account_id`` is None.
    """

    account_id: Optional[int]
    account_number: str
    name: str


def resolve_accounts(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedAccount]:
    """
    Return the accounts that record locators identify, in one query.

    :param record_locators: The record locators of accounts. None is allowed, for a charge without an account.
    :returns: The account for each record locator, including those whose account does not exist.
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
    """
    The Smarter API key that a record locator in a charge identifies.

    A program, such as a script or a website's server, authenticates with an API key where a person would sign in. The
    usage by API key therefore shows which program caused the cost. :func:`resolve_api_keys` creates one
    ``ResolvedApiKey`` for each record locator that it receives.

    **Fields**

    - ``key_id``: the key's public identifier, not its secret token. It is None if the request was sent without an API
      key. The record locator contains it, so it is known even if the key was deleted.
    - ``name``: the key's name, or an empty string if the key was deleted.
    """

    key_id: Optional[str]
    name: str


def api_key_id(record_locator: Optional[str]) -> Optional[str]:
    """
    Return the ``key_id`` that the record locator of a Smarter API key contains.

    :param record_locator: The record locator, or None.
    :returns: The ``key_id``, or None if there is no record locator.
    """
    if not record_locator:
        return None
    retval = record_locator[len(API_KEY_PREFIX) + 1 :]
    return retval


def api_key_locator(key_id: str) -> str:
    """
    Return the record locator of the Smarter API key with a ``key_id``.

    :param key_id: The ``key_id``, a UUID.
    :returns: The record locator.
    :raises ValueError: If ``key_id`` is not a valid UUID.
    """
    parsed = uuid.UUID(key_id)
    retval = f"{API_KEY_PREFIX}-{parsed}"
    return retval


def resolve_api_keys(record_locators: Iterable[Optional[str]]) -> dict[Optional[str], ResolvedApiKey]:
    """
    Return the Smarter API keys that record locators identify, in one query.

    :param record_locators: The record locators of API keys. None is allowed, for a request without an API key.
    :returns: The API key for each record locator, including those whose key does not exist.
    """
    key_ids_by_locator: dict[Optional[str], Optional[str]] = {}
    for record_locator in record_locators:
        key_ids_by_locator[record_locator] = api_key_id(record_locator)
    key_ids = [key_id for key_id in key_ids_by_locator.values() if key_id is not None]
    # the drf app is built on this one, so its model comes from the registry.
    smarter_auth_token_model = registry.get_model(SAMKinds.AUTH_TOKEN_V2.value)
    rows = smarter_auth_token_model._default_manager.filter(key_id__in=key_ids).values("key_id", "name")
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
