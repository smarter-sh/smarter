"""
The account reports: the account summary and an account's detail.

The account summary has one row per account, with when it was created, when it was last active, its users, and its
requests, tokens and cost in one month. An account's detail has its attributes, its users, how many of each kind of
resource it has (the dashboard's counts, for the whole account), its users' latest journaled commands (the dashboard's
Recent Activity), and its usage by month.

An account's usage is its own charges (:data:`~smarter.apps.core.account.reports.charges.ACCOUNT_PREFIX`): every LLM
call that any of its users made, aggregated or not, as its budgets read it. Its last activity is the later of its last
charge, at any time, and its users' last sign-in.

Who sees which accounts is :func:`~smarter.apps.core.account.reports.scope.usage_scope`'s decision: a superuser every
account, an account's administrator their account. Anyone else sees none: an account's usage is every one of its users'.
"""

from datetime import date, datetime, timedelta
from typing import Optional

from django.db.models import Count, Max

from smarter.apps.backoffice.console.dashboard.views.activity import (
    ACTIVITY_COMMANDS,
    journal_total_tokens,
)
from smarter.apps.core.account.api.web.reports.contract import (
    AccountActivity,
    AccountDetailQuery,
    AccountDetailReport,
    AccountSummaryQuery,
    AccountSummaryReport,
    AccountSummaryRow,
    ResourceCount,
)
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.account.models.charge import (
    Actuals,
    get_daily_actuals,
    get_last_charged,
    get_lifetime_actuals,
)
from smarter.apps.core.account.reports.scope import usage_scope
from smarter.apps.core.account.reports.users import (
    add_actuals,
    owned_resource_models,
    usage_months,
    usage_totals,
    visible_accounts,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.reports.periods import (
    next_period_start,
    period_start,
    range_bounds,
    report_range,
    today_utc,
)


def month_range(month: Optional[str], today: date) -> tuple[date, date]:
    """
    Return the first and last days of a month.

    :param month: The month, YYYY-MM, already validated, or None for the month of today.
    :param today: Today, in UTC.
    :returns: The month's first and last days.
    """
    if month is None:
        first_day = period_start("month", today)
    else:
        year_text, month_text = month.split("-")
        first_day = date(int(year_text), int(month_text), 1)
    next_month = next_period_start("month", first_day)
    last_day = next_month - timedelta(days=1)
    return first_day, last_day


def month_actuals(locators: list[str], start: date, end: date) -> dict[str, Actuals]:
    """
    Return what each of several resources spent in a range of days.

    :param locators: The resources' record locators.
    :param start: The range's first day.
    :param end: The range's last day.
    :returns: Each resource's actuals, empty for one that spent nothing.
    """
    first_time, _ = range_bounds(start, end)
    daily = get_daily_actuals(locators, first_time)
    retval: dict[str, Actuals] = {}
    for locator, days in daily.items():
        actuals = Actuals()
        for day, day_actuals in days.items():
            if day > end:
                continue
            add_actuals(actuals, day_actuals)
        retval[locator] = actuals
    return retval


def latest(first: Optional[datetime], second: Optional[datetime]) -> Optional[datetime]:
    """
    Return the later of two times.

    :param first: A time, or None.
    :param second: Another, or None.
    :returns: The later, or the one that isn't None, or None.
    """
    if first is None:
        return second
    if second is None:
        return first
    if second > first:
        return second
    return first


def build_account_summary(user_profile: UserProfile, query: AccountSummaryQuery) -> AccountSummaryReport:
    """
    Return the account summary, as a user may see it.

    :param user_profile: The signed-in user's profile.
    :param query: The month, and the Account filter.
    :returns: The report: none of the accounts for a user who administers none.
    """
    scope = usage_scope(user_profile)
    start, end = month_range(query.month, today_utc())
    accounts = visible_accounts(user_profile, scope)
    if scope == "own":
        accounts = accounts.none()
    if query.account:
        accounts = accounts.filter(company_name__icontains=query.account)
    accounts = accounts.order_by("company_name", "pk")
    account_list: list[Account] = list(accounts)
    account_ids = [account.pk for account in account_list]
    profiles = UserProfile.objects.filter(account_id__in=account_ids)
    user_rows = profiles.values("account_id").annotate(
        users=Count("id"),
        last_login=Max("user__last_login"),
    )
    users_by_account = {row["account_id"]: row for row in user_rows}
    locators = [account.record_locator for account in account_list]
    usage = month_actuals(locators, start, end)
    last_charged = get_last_charged(locators)
    all_actuals = Actuals()
    all_users = 0
    rows: list[AccountSummaryRow] = []
    for account in account_list:
        locator = account.record_locator
        users = users_by_account.get(account.pk, {})
        actuals = usage[locator]
        add_actuals(all_actuals, actuals)
        user_count = users.get("users", 0)
        all_users += user_count
        last_activity = latest(last_charged.get(locator), users.get("last_login"))
        totals = usage_totals(actuals)
        row = AccountSummaryRow(
            account_id=account.pk,
            account_number=account.account_number or "",
            company_name=account.company_name or "",
            is_active=account.is_active,
            created_at=account.created_at,
            last_activity=last_activity,
            users=user_count,
            **totals.model_dump(),
        )
        rows.append(row)
    retval = AccountSummaryReport(
        scope=scope,
        month=start.strftime("%Y-%m"),
        start=start,
        end=end,
        account=query.account,
        users=all_users,
        totals=usage_totals(all_actuals),
        accounts=rows,
    )
    return retval


ACTIVITY_SIZE = 10
"""The journaled commands that an account's detail lists."""


def detail_account(user_profile: UserProfile, account_id: int) -> Optional[Account]:
    """
    Return an account whose detail a user may see.

    :param user_profile: The signed-in user's profile.
    :param account_id: The account's id.
    :returns: The account, with its parent, or None if there is none that they may see: a user who administers no
        account sees none.
    """
    scope = usage_scope(user_profile)
    if scope == "own":
        return None
    accounts = visible_accounts(user_profile, scope).select_related("parent")
    retval = accounts.filter(pk=account_id).first()
    return retval


def account_resources(account: Account) -> list[ResourceCount]:
    """
    Return how many resources of each kind an account's users own.

    :param account: The account.
    :returns: A count for every kind that a user may own, by kind, including the kinds that it has none of.
    """
    retval: list[ResourceCount] = []
    for model_class in owned_resource_models():
        rows = model_class._default_manager.filter(user_profile__account_id=account.pk)
        count = rows.count()
        resource_count = ResourceCount(kind=model_class.__name__, count=count)
        retval.append(resource_count)
    return retval


def account_activity(account: Account) -> list[AccountActivity]:
    """
    Return the latest journaled commands of an account's users, as the dashboard's Recent Activity lists them.

    :param account: The account.
    :returns: The latest :data:`ACTIVITY_SIZE` of them, newest first.
    """
    account_user_ids = UserProfile.objects.filter(account_id=account.pk).values("user_id")
    entries = SAMJournal.objects.filter(command__in=ACTIVITY_COMMANDS, user_id__in=account_user_ids)
    entries = entries.select_related("user").order_by("-created_at")
    retval: list[AccountActivity] = []
    for entry in entries[:ACTIVITY_SIZE]:
        username = None
        if entry.user is not None:
            username = entry.user.username
        activity = AccountActivity(
            created_at=entry.created_at,
            username=username,
            thing=entry.thing,
            command=entry.command,
            status_code=entry.status_code,
            total_tokens=journal_total_tokens(entry.command, entry.response),
        )
        retval.append(activity)
    return retval


def build_account_detail(user_profile: UserProfile, account: Account, query: AccountDetailQuery) -> AccountDetailReport:
    """
    Return an account's detail: its attributes, users, resources, recent activity and usage by month.

    :param user_profile: The signed-in user's profile.
    :param account: The account to report on, one that :func:`detail_account` found.
    :param query: The report's range.
    :returns: The report.
    :raises UsageQueryError: if the range ends before it starts, or has too many months.
    """
    scope = usage_scope(user_profile)
    first_day, last_day = report_range("month", query.start, query.end, today_utc())
    month_start = period_start("month", first_day)
    locator = account.record_locator
    months, months_actuals = usage_months(locator, month_start, last_day)
    lifetime = get_lifetime_actuals([locator])[locator]
    last_charged = get_last_charged([locator]).get(locator)
    profiles = UserProfile.objects.filter(account_id=account.pk)
    users = profiles.aggregate(users=Count("id"), last_login=Max("user__last_login"))
    last_login = users["last_login"]
    pending = LLMClient.objects.filter(user_profile__account_id=account.pk, deployed=False)
    parent = None
    if account.parent is not None:
        parent = account.parent.company_name
    retval = AccountDetailReport(
        scope=scope,
        account_id=account.pk,
        account_number=account.account_number or "",
        company_name=account.company_name or "",
        is_active=account.is_active,
        is_default_account=account.is_default_account,
        parent=parent,
        phone_number=account.phone_number or "",
        address1=account.address1 or "",
        address2=account.address2 or "",
        city=account.city or "",
        state=account.state or "",
        postal_code=account.postal_code or "",
        country=account.country or "",
        language=account.language or "",
        timezone=account.timezone or "",
        currency=account.currency or "",
        created_at=account.created_at,
        updated_at=account.updated_at,
        users=users["users"],
        last_login=last_login,
        last_activity=latest(last_charged, last_login),
        pending_deployments=pending.count(),
        resources=account_resources(account),
        journal_enabled=switch_is_active(SmarterWaffleSwitches.ENABLE_JOURNAL),
        activity=account_activity(account),
        start=month_start,
        end=last_day,
        lifetime=usage_totals(lifetime),
        totals=usage_totals(months_actuals),
        months=months,
    )
    return retval


__all__ = [
    "ACTIVITY_SIZE",
    "account_activity",
    "account_resources",
    "build_account_detail",
    "build_account_summary",
    "detail_account",
    "latest",
    "month_actuals",
    "month_range",
]
