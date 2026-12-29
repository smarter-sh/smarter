"""
The Proxies' month-end usage report, for one account or the whole platform.

It lists the requests, tokens and cost of every Proxy in one month.

It is the report that :class:`~smarter.apps.backoffice.proxy.models.ProxyReportDistributionList` receives on the 1st of
each month, as a PDF (:mod:`smarter.apps.backoffice.proxy.reports.month_end_pdf`), sent by
:mod:`smarter.apps.backoffice.proxy.reports.month_end_delivery`. It is built from the Proxies' journal entries and
charges, with the helpers of the web console's usage reports (:mod:`smarter.apps.backoffice.proxy.reports.usage`), so
that both report the same numbers.

Months are in UTC, the platform's time zone.
"""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone
from pydantic import Field

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyUsageAccount,
    ProxyUsageApiKey,
    ProxyUsageLlmModel,
    ProxyUsageModel,
    ProxyUsagePeriod,
    ProxyUsageStatus,
    ProxyUsageTotals,
    ProxyUsageUser,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import Account, Charge, ChargeTypes, UserProfile
from smarter.apps.core.account.reports.charges import (
    ACCOUNT_COLUMN,
    annotate_siblings,
    grouped,
    locator_id,
)
from smarter.apps.core.account.reports.entries import entry_counts
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.models import SAMJournal
from smarter.lib.reports.periods import next_period_start
from smarter.lib.typing import SmarterDictType

from .usage import (
    costliest_first,
    merged,
    report_accounts,
    report_api_keys,
    report_models,
    report_periods,
    report_statuses,
    report_users,
    sum_periods,
    token_totals,
)

ALL_ACCOUNTS = "All accounts"
"""The name of the whole platform's report, which every account's usage is part of."""


class MonthEndProxy(ProxyUsageTotals):
    """One Proxy's usage in the month."""

    proxy_id: int
    name: str
    provider: str = Field(..., description="The name of the Proxy's provider, or empty if it has none.")


class MonthEndReport(ProxyUsageModel):
    """
    One month of every Proxy's usage, for one account or the whole platform.

    Each list is the costliest first, except :attr:`days`, which is oldest first, with a row for every day of the
    month.
    """

    month: date = Field(..., description="The month's first day.")
    end: date = Field(..., description="The month's last day.")
    account_id: Optional[int] = Field(..., description="The account's id, or null for the whole platform.")
    account_name: str = Field(..., description="The account's company name, or All accounts.")
    generated_at: datetime
    totals: ProxyUsageTotals
    proxies: list[MonthEndProxy]
    days: list[ProxyUsagePeriod]
    accounts: list[ProxyUsageAccount] = Field(..., description="Empty in an account's own report.")
    users: list[ProxyUsageUser]
    api_keys: list[ProxyUsageApiKey]
    models: list[ProxyUsageLlmModel]
    statuses: list[ProxyUsageStatus]

    @property
    def title(self) -> str:
        """Return the report's title, e.g. ``Proxy usage, November 2026``."""
        month_name = self.month.strftime("%B %Y")
        retval = f"Proxy usage, {month_name}"
        return retval


def format_count(value: int) -> str:
    """
    Return a count with thousands separators, e.g. ``12,345``.

    :param value: The count.
    :returns: The count, formatted.
    """
    retval = f"{value:,}"
    return retval


def format_cost(value: float) -> str:
    """
    Return a cost in USD, in cents, or in hundredths of a cent when it is less than one cent.

    :param value: The cost.
    :returns: The cost, formatted, e.g. ``$1,234.50`` or ``$0.0042``.
    """
    if 0 < value < 0.01:
        retval = f"${value:.4f}"
        return retval
    retval = f"${value:,.2f}"
    return retval


def first_day_of_month(day: date) -> date:
    """
    Return the first day of a day's month.

    :param day: Any day.
    :returns: The first day of its month.
    """
    retval = day.replace(day=1)
    return retval


def previous_month(today: date) -> date:
    """
    Return the first day of the month before today's: the month that a report sent today is about.

    :param today: Today, in UTC.
    :returns: The first day of the previous month.
    """
    this_month = first_day_of_month(today)
    last_day_of_previous_month = this_month - timedelta(days=1)
    retval = first_day_of_month(last_day_of_previous_month)
    return retval


def last_day_of_month(month: date) -> date:
    """
    Return the last day of a month.

    :param month: The month's first day.
    :returns: Its last day.
    """
    next_month = next_period_start("month", month)
    retval = next_month - timedelta(days=1)
    return retval


def parse_month(text: str) -> date:
    """
    Parse a month written as ``YYYY-MM``, e.g. ``2026-11``.

    :param text: The month.
    :returns: Its first day.
    :raises ValueError: if the text is not a month.
    """
    parsed = datetime.strptime(text.strip(), "%Y-%m")
    retval = parsed.date()
    return retval


PROXY_PREFIX = "proxy-"
"""The beginning of every Proxy's record locator."""


def month_bounds(month: date) -> tuple[datetime, datetime]:
    """
    Return the times that a month covers.

    :param month: The month's first day.
    :returns: Its first time, and the first time of the next month, in UTC.
    """
    next_month = next_period_start("month", month)
    first_time = datetime.combine(month, time.min, tzinfo=dt_timezone.utc)
    after_last_time = datetime.combine(next_month, time.min, tzinfo=dt_timezone.utc)
    return first_time, after_last_time


def month_entries(month: date, account: Optional[Account]) -> QuerySet[SAMJournal]:
    """
    Return the journal entries of every Proxy's requests in a month, of one account or of the whole platform.

    :param month: The month's first day.
    :param account: The account, or None for every account.
    :returns: The entries.
    """
    first_time, after_last_time = month_bounds(month)
    entries = SAMJournal.objects.filter(
        thing=SmarterJournalThings.PROXY.value,
        command=SmarterJournalCliCommands.PASSTHROUGH.value,
        resource_locator__startswith=PROXY_PREFIX,
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    if account is not None:
        account_users = UserProfile.objects.filter(account=account).values("user_id")
        entries = entries.filter(user_id__in=account_users)
    return entries


def month_charges(month: date, account: Optional[Account]) -> QuerySet[Charge]:
    """
    Return every Proxy's charges for model calls in a month, of one account or of the whole platform.

    :param month: The month's first day.
    :param account: The account, or None for every account.
    :returns: The charges, with the columns of :func:`~smarter.apps.core.account.reports.charges.annotate_siblings`.
    """
    first_time, after_last_time = month_bounds(month)
    charges = Charge.objects.filter(
        resource_locator__startswith=PROXY_PREFIX,
        charge_type=ChargeTypes.PROMPT_COMPLETION.value,
        created_at__gte=first_time,
        created_at__lt=after_last_time,
    )
    charges = annotate_siblings(charges)
    if account is not None:
        charges = charges.filter(**{ACCOUNT_COLUMN: account.record_locator})
    return charges


def report_proxies(entries: QuerySet[SAMJournal], charges: QuerySet[Charge]) -> list[MonthEndProxy]:
    """
    Return each Proxy's usage, the costliest first.

    :param entries: The entries.
    :param charges: The charges.
    :returns: One entry per Proxy, that still exists.
    """
    counts = entry_counts(entries, "resource_locator")
    tokens: dict[object, SmarterDictType] = {}
    for row in grouped(charges, "resource_locator"):
        tokens[row["resource_locator"]] = token_totals(row)
    totals_by_proxy = merged(counts, tokens)
    ids_by_locator: dict[object, Optional[int]] = {}
    for record_locator in totals_by_proxy:
        ids_by_locator[record_locator] = locator_id(Proxy, str(record_locator))
    ids = [proxy_id for proxy_id in ids_by_locator.values() if proxy_id is not None]
    names: dict[int, SmarterDictType] = {}
    for proxy_row in Proxy.objects.filter(id__in=ids).values("id", "name", "provider__name"):
        names[proxy_row["id"]] = dict(proxy_row)
    retval: list[MonthEndProxy] = []
    for record_locator, totals in costliest_first(totals_by_proxy.items()):
        proxy_id = ids_by_locator[record_locator]
        found = names.get(proxy_id) if proxy_id is not None else None
        if found is None:
            continue
        provider = found["provider__name"] or ""
        retval.append(MonthEndProxy(proxy_id=found["id"], name=found["name"], provider=provider, **totals))
    return retval


def build_month_end_report(month: date, account: Optional[Account]) -> MonthEndReport:
    """
    Build the month-end report of one account, or of the whole platform.

    :param month: The month's first day.
    :param account: The account, or None for the whole platform.
    :returns: The report.
    """
    end = last_day_of_month(month)
    entries = month_entries(month, account)
    charges = month_charges(month, account)
    days = report_periods(entries, charges, "day", month, end)
    account_id: Optional[int] = None
    account_name = ALL_ACCOUNTS
    accounts: list[ProxyUsageAccount] = []
    if account is None:
        accounts = report_accounts(entries, charges)
    else:
        account_id = account.pk
        account_name = str(account.company_name)
    report = MonthEndReport(
        month=month,
        end=end,
        account_id=account_id,
        account_name=account_name,
        generated_at=timezone.now(),
        totals=sum_periods(days),
        proxies=report_proxies(entries, charges),
        days=days,
        accounts=accounts,
        users=report_users(entries, charges),
        api_keys=report_api_keys(entries, charges),
        models=report_models(charges),
        statuses=report_statuses(entries),
    )
    return report
