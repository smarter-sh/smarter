"""
The account reports: who the users of an account are, and what they have spent.

An administrator uses these reports to see which people have access to an account, when each last signed in, and how
much of the account's spending each is responsible for.

**What it provides**

- **The user list**: :func:`build_users_report` returns every user that the signed-in user may see, grouped by account,
  with the time of their last sign-in, whether they are active, and their lifetime usage.
- **The list's Account filter**: :func:`build_account_choices` returns the accounts whose company name contains the text
  that the user typed.
- **The detail of one user**: :func:`build_user_detail` returns the user's usage by month, and the resources that they
  own. The caller first obtains the user's profile from :func:`detail_profile`, which enforces the permission.

**Where the usage comes from**

A user's usage is the sum of the charges to their :class:`~smarter.apps.core.account.models.UserProfile`, the same
charges that budgets read. It includes every LLM call that the user made, whether or not the charge has been aggregated.
Smarter doesn't charge the calls of tools to the user, so the tokens of an LLM call that used a tool are counted once.

**Who sees whom**

:func:`~smarter.apps.core.account.reports.scope.usage_scope` decides. A superuser sees every account, an account's
administrator sees their own account, and everyone else sees only themselves.
"""

import functools
from datetime import date, timedelta
from typing import Optional

from django.apps import apps
from django.db.models import QuerySet

from smarter.apps.core.account.api.web.reports.contract import (
    MAX_ACCOUNT_CHOICES,
    AccountChoice,
    AccountChoices,
    AccountChoicesQuery,
    AccountUser,
    AccountUsersBand,
    AccountUsersQuery,
    AccountUsersReport,
    OwnedResource,
    UserDetailQuery,
    UserDetailReport,
    UserUsageMonth,
    UserUsageTotals,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.account.models.charge import (
    Actuals,
    get_daily_actuals,
    get_lifetime_actuals,
)
from smarter.apps.core.account.models.metadata_with_ownership import (
    MetaDataWithOwnershipModel,
)
from smarter.lib.reports.contract import UsageScope
from smarter.lib.reports.periods import (
    next_period_start,
    period_start,
    period_starts,
    range_bounds,
    report_range,
    today_utc,
)

from .scope import usage_scope


def visible_profiles(user_profile: UserProfile, scope: UsageScope) -> QuerySet[UserProfile]:
    """
    Return the user profiles that a user may see in the account reports.

    :param user_profile: The signed-in user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: Every profile for the scope ``all``, the profiles of the user's account for ``account``, or only the
        user's own profile for ``own``.
    """
    profiles = UserProfile.objects.all()
    if scope == "account":
        profiles = profiles.filter(account=user_profile.account)
    if scope == "own":
        profiles = profiles.filter(pk=user_profile.pk)
    return profiles


def visible_accounts(user_profile: UserProfile, scope: UsageScope) -> QuerySet[Account]:
    """
    Return the accounts that a user may see in the account reports.

    :param user_profile: The signed-in user's profile.
    :param scope: The user's :func:`~smarter.apps.core.account.reports.scope.usage_scope`.
    :returns: Every account for the scope ``all``, otherwise only the user's own.
    """
    accounts = Account.objects.all()
    if scope != "all":
        accounts = accounts.filter(pk=user_profile.account.pk)
    return accounts


def usage_totals(actuals: Actuals) -> UserUsageTotals:
    """
    Convert a resource's actuals into the totals that the reports' JSON contains.

    :param actuals: The actuals of a resource, such as a user profile.
    :returns: The totals, with the cost in USD as a float.
    """
    retval = UserUsageTotals(
        requests=actuals.records,
        prompt_tokens=actuals.prompt_tokens,
        completion_tokens=actuals.completion_tokens,
        total_tokens=actuals.total_tokens,
        cost=float(actuals.total_cost),
    )
    return retval


def add_actuals(totals: Actuals, more: Actuals) -> None:
    """
    Add one set of actuals to another, in place.

    :param totals: The running totals, which this modifies.
    :param more: The actuals to add.
    """
    totals.records += more.records
    totals.prompt_tokens += more.prompt_tokens
    totals.completion_tokens += more.completion_tokens
    totals.total_tokens += more.total_tokens
    totals.total_cost += more.total_cost


def full_name(user: User) -> str:
    """
    Return a user's first and last names, separated by a space.

    :param user: The user.
    :returns: The names that the user has, or an empty string if the user has neither.
    """
    names = [user.first_name or "", user.last_name or ""]
    retval = " ".join(name for name in names if name)
    return retval


def account_user(profile: UserProfile, actuals: Actuals) -> AccountUser:
    """
    Build one row of the user list.

    :param profile: The user's profile, with its user.
    :param actuals: The profile's lifetime actuals.
    :returns: The row.
    """
    user = profile.user
    totals = usage_totals(actuals)
    retval = AccountUser(
        user_profile_id=profile.pk,
        username=user.username,
        full_name=full_name(user),
        email=user.email or "",
        is_active=user.is_active,
        is_account_admin=user_administers_account(user, profile),
        date_joined=profile.created_at,
        last_login=user.last_login,
        **totals.model_dump(),
    )
    return retval


def build_users_report(user_profile: UserProfile, query: AccountUsersQuery) -> AccountUsersReport:
    """
    Build the user list: the users that the signed-in user may see, grouped by account, with their lifetime usage.

    :param user_profile: The signed-in user's profile.
    :param query: The report's query, which contains the Account filter.
    :returns: The report. An account without any users is omitted.
    """
    scope = usage_scope(user_profile)
    profiles = visible_profiles(user_profile, scope).select_related("user", "account")
    if query.account:
        profiles = profiles.filter(account__company_name__icontains=query.account)
    profiles = profiles.order_by("account__company_name", "account_id", "user__username", "pk")
    profile_list = list(profiles)
    locators = [profile.record_locator for profile in profile_list]
    lifetime = get_lifetime_actuals(locators)
    bands: dict[int, AccountUsersBand] = {}
    band_actuals: dict[int, Actuals] = {}
    all_actuals = Actuals()
    for profile in profile_list:
        account = profile.account
        if account.pk not in bands:
            bands[account.pk] = AccountUsersBand(
                account_id=account.pk,
                account_number=account.account_number or "",
                company_name=account.company_name or "",
                is_active=account.is_active,
                totals=UserUsageTotals(),
                users=[],
            )
            band_actuals[account.pk] = Actuals()
        band = bands[account.pk]
        actuals = lifetime[profile.record_locator]
        row = account_user(profile, actuals)
        band.users.append(row)
        add_actuals(band_actuals[account.pk], actuals)
        add_actuals(all_actuals, actuals)
    for account_id, band in bands.items():
        band.totals = usage_totals(band_actuals[account_id])
    retval = AccountUsersReport(
        scope=scope,
        account=query.account,
        users=len(profile_list),
        totals=usage_totals(all_actuals),
        accounts=list(bands.values()),
    )
    return retval


def build_account_choices(user_profile: UserProfile, query: AccountChoicesQuery) -> AccountChoices:
    """
    Return the accounts that the user list's Account filter suggests for the text that the user typed.

    :param user_profile: The signed-in user's profile.
    :param query: The query, which contains the text.
    :returns: The accounts that the user may see and whose company name contains the text, in order of company name, or
        all accounts that the user may see if the text is empty. There are at most
        :data:`~smarter.apps.core.account.api.web.reports.contract.MAX_ACCOUNT_CHOICES`.
    """
    scope = usage_scope(user_profile)
    accounts = visible_accounts(user_profile, scope)
    text = query.q.strip()
    if text:
        accounts = accounts.filter(company_name__icontains=text)
    accounts = accounts.order_by("company_name", "pk")[:MAX_ACCOUNT_CHOICES]
    choices: list[AccountChoice] = []
    for account in accounts:
        choice = AccountChoice(
            account_id=account.pk,
            account_number=account.account_number or "",
            company_name=account.company_name or "",
        )
        choices.append(choice)
    retval = AccountChoices(query=text, accounts=choices)
    return retval


def detail_profile(user_profile: UserProfile, user_profile_id: int) -> Optional[UserProfile]:
    """
    Return the user profile with an id, if the signed-in user may see its detail.

    :param user_profile: The signed-in user's profile.
    :param user_profile_id: The id of the profile to return.
    :returns: The profile, with its user and account, or None if it does not exist or the signed-in user may not see it.
    """
    scope = usage_scope(user_profile)
    profiles = visible_profiles(user_profile, scope).select_related("user", "account")
    retval = profiles.filter(pk=user_profile_id).first()
    return retval


NOT_RESOURCES = (("prompt", "Prompt"),)
"""
The owned models that a user's detail omits, by app label and model name.

A Prompt has an owner, but it is a chat session, one per conversation, and not a resource that the user built.
"""


@functools.cache
def owned_resource_models() -> tuple[type[MetaDataWithOwnershipModel], ...]:
    """
    Return the models of the resources that a user can own: every concrete model that has an owner.

    The parent models of multi-table inheritance and the models in :data:`NOT_RESOURCES` are excluded. The result is
    cached for the lifetime of the process.

    :returns: The models, in order of name.
    """
    candidates: list[type[MetaDataWithOwnershipModel]] = []
    for model_class in apps.get_models():
        if not issubclass(model_class, MetaDataWithOwnershipModel):
            continue
        if model_class._meta.proxy:
            continue
        candidates.append(model_class)
    # a parent of multi-table inheritance, e.g. ConnectionBase, has a row for each of its children's: only the
    # children are listed, so that a resource is listed once, as its own kind.
    parents: set[type] = set()
    for model_class in candidates:
        for parent in model_class._meta.parents:
            parents.add(parent)
    found: list[type[MetaDataWithOwnershipModel]] = []
    for model_class in candidates:
        if model_class in parents:
            continue
        identity = (model_class._meta.app_label, model_class.__name__)
        if identity in NOT_RESOURCES:
            continue
        found.append(model_class)
    found.sort(key=lambda model_class: model_class.__name__)
    retval = tuple(found)
    return retval


def owned_resources(profile: UserProfile) -> list[OwnedResource]:
    """
    Return the resources that a user owns, with the lifetime usage of each.

    :param profile: The user's profile. A profile, not a user, owns a resource, so the resources are those of one
        account.
    :returns: The resources, in order of kind and name. Smarter never discloses the primary key of an API key, which is
        the digest of its token, so an API key has no ``resource_id``.
    """
    found: list[tuple[str, MetaDataWithOwnershipModel]] = []
    for model_class in owned_resource_models():
        rows = model_class._default_manager.filter(user_profile_id=profile.pk)
        rows = rows.only("name", "created_at", "updated_at").order_by("name", "pk")
        for row in rows:
            found.append((model_class.__name__, row))
    locators = [row.record_locator for _, row in found]
    lifetime = get_lifetime_actuals(locators)
    retval: list[OwnedResource] = []
    for kind, row in found:
        totals = usage_totals(lifetime[row.record_locator])
        # a Smarter API key's primary key is the digest of its token, which is never sent: only a number is an id.
        resource_id = row.pk if isinstance(row.pk, int) else None
        resource = OwnedResource(
            kind=kind,
            resource_id=resource_id,
            name=row.name or "",
            created_at=row.created_at,
            updated_at=row.updated_at,
            **totals.model_dump(),
        )
        retval.append(resource)
    return retval


def usage_months(locator: str, start: date, end: date) -> tuple[list[UserUsageMonth], Actuals]:
    """
    Return the usage of a user profile or an account in each month of a range.

    :param locator: The record locator of the user profile, or of the account.
    :param start: The first day of the range's first month.
    :param end: The range's last day.
    :returns: Every month of the range, oldest first, and the sum of the months' actuals. The last month ends on
        ``end``, and excludes any later usage.
    """
    starts = period_starts("month", start, end)
    first_time, _ = range_bounds(starts[0], end)
    days = get_daily_actuals([locator], first_time)[locator]
    actuals_by_month: dict[date, Actuals] = {}
    for month_start in starts:
        actuals_by_month[month_start] = Actuals()
    all_actuals = Actuals()
    for day, day_actuals in days.items():
        if day > end:
            continue
        month_start = period_start("month", day)
        if month_start not in actuals_by_month:
            continue
        add_actuals(actuals_by_month[month_start], day_actuals)
        add_actuals(all_actuals, day_actuals)
    months: list[UserUsageMonth] = []
    for month_start, actuals in actuals_by_month.items():
        next_month_start = next_period_start("month", month_start)
        month_end = min(next_month_start - timedelta(days=1), end)
        totals = usage_totals(actuals)
        month = UserUsageMonth(start=month_start, end=month_end, **totals.model_dump())
        months.append(month)
    return months, all_actuals


def build_user_detail(user_profile: UserProfile, profile: UserProfile, query: UserDetailQuery) -> UserDetailReport:
    """
    Build the detail of one user: who they are, their usage by month, and the resources that they own.

    :param user_profile: The signed-in user's profile.
    :param profile: The profile to report on, which :func:`detail_profile` returned.
    :param query: The report's range of dates.
    :returns: The report.
    :raises UsageQueryError: If the range ends before it starts, or has too many months.
    """
    scope = usage_scope(user_profile)
    first_day, last_day = report_range("month", query.start, query.end, today_utc())
    month_start = period_start("month", first_day)
    locator = profile.record_locator
    months, months_actuals = usage_months(locator, month_start, last_day)
    lifetime = get_lifetime_actuals([locator])[locator]
    user = profile.user
    account = profile.account
    retval = UserDetailReport(
        scope=scope,
        user_profile_id=profile.pk,
        username=user.username,
        full_name=full_name(user),
        email=user.email or "",
        is_active=user.is_active,
        is_account_admin=user_administers_account(user, profile),
        date_joined=profile.created_at,
        last_login=user.last_login,
        account_id=account.pk,
        account_number=account.account_number or "",
        company_name=account.company_name or "",
        start=month_start,
        end=last_day,
        lifetime=usage_totals(lifetime),
        totals=usage_totals(months_actuals),
        months=months,
        resources=owned_resources(profile),
    )
    return retval


__all__ = [
    "NOT_RESOURCES",
    "account_user",
    "add_actuals",
    "build_account_choices",
    "build_user_detail",
    "build_users_report",
    "detail_profile",
    "full_name",
    "owned_resource_models",
    "owned_resources",
    "usage_months",
    "usage_totals",
    "visible_accounts",
    "visible_profiles",
]
