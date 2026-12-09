"""
The Proxies' month-end usage report: one month of every Proxy's requests, tokens and cost, for one account or the.

whole platform.

It is the report that :class:`~smarter.apps.proxy.models.ProxyReportDistributionList` receives on the 1st of each
month, as a PDF (:mod:`smarter.apps.proxy.reports.month_end_pdf`), sent by
:mod:`smarter.apps.proxy.reports.month_end_delivery`. It is built from
:class:`~smarter.apps.proxy.models.ProxyRequestRecord` rows with the helpers of the web console's usage reports
(:mod:`smarter.apps.proxy.reports.usage`), so that both report the same numbers.

Months are in UTC, the platform's time zone.
"""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone
from pydantic import Field

from smarter.apps.account.models import Account
from smarter.apps.proxy.api.web.reports.usage_contract import (
    ProxyUsageAccount,
    ProxyUsageApiKey,
    ProxyUsageLlmModel,
    ProxyUsageModel,
    ProxyUsagePath,
    ProxyUsagePeriod,
    ProxyUsageStatus,
    ProxyUsageTotals,
    ProxyUsageUser,
)
from smarter.apps.proxy.models import ProxyRequestRecord
from smarter.apps.proxy.reports.usage import (
    next_period_start,
    report_accounts,
    report_api_keys,
    report_models,
    report_paths,
    report_periods,
    report_statuses,
    report_users,
    sums,
    totals_of,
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
    paths: list[ProxyUsagePath]
    statuses: list[ProxyUsageStatus]

    @property
    def title(self) -> str:
        """The report's title, e.g. ``Proxy usage, November 2026``."""
        month_name = self.month.strftime("%B %Y")
        retval = f"Proxy usage, {month_name}"
        return retval


def format_count(value: int) -> str:
    """
    A count with thousands separators, e.g. ``12,345``.

    :param value: The count.
    :returns: The count, formatted.
    """
    retval = f"{value:,}"
    return retval


def format_cost(value: float) -> str:
    """
    A cost in USD, in cents, or in hundredths of a cent when it is less than one cent.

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
    The first day of a day's month.

    :param day: Any day.
    :returns: The first day of its month.
    """
    retval = day.replace(day=1)
    return retval


def previous_month(today: date) -> date:
    """
    The first day of the month before today's: the month that a report sent today is about.

    :param today: Today, in UTC.
    :returns: The first day of the previous month.
    """
    this_month = first_day_of_month(today)
    last_day_of_previous_month = this_month - timedelta(days=1)
    retval = first_day_of_month(last_day_of_previous_month)
    return retval


def last_day_of_month(month: date) -> date:
    """
    The last day of a month.

    :param month: The month's first day.
    :returns: Its last day.
    """
    next_month = next_period_start("month", month)
    retval = next_month - timedelta(days=1)
    return retval


def parse_month(text: str) -> date:
    """
    A month written as ``YYYY-MM``, e.g. ``2026-11``.

    :param text: The month.
    :returns: Its first day.
    :raises ValueError: if the text is not a month.
    """
    parsed = datetime.strptime(text.strip(), "%Y-%m")
    retval = parsed.date()
    return retval


def month_records(month: date, account: Optional[Account]) -> QuerySet[ProxyRequestRecord]:
    """
    The records of a month, of one account or of the whole platform.

    :param month: The month's first day.
    :param account: The account, or None for every account.
    :returns: The records.
    """
    next_month = next_period_start("month", month)
    first_time = datetime.combine(month, time.min, tzinfo=dt_timezone.utc)
    after_last_time = datetime.combine(next_month, time.min, tzinfo=dt_timezone.utc)
    records = ProxyRequestRecord.objects.filter(created_at__gte=first_time, created_at__lt=after_last_time)
    if account is not None:
        records = records.filter(account=account)
    return records


def report_proxies(records: QuerySet[ProxyRequestRecord]) -> list[MonthEndProxy]:
    """
    Each Proxy's usage, the costliest first.

    :param records: The records.
    :returns: One entry per Proxy.
    """
    rows = records.values("proxy_id", "proxy__name", "proxy__provider__name")
    rows = rows.annotate(**sums()).order_by("-cost", "-total_tokens", "proxy__name")
    retval: list[MonthEndProxy] = []
    for row in rows:
        provider = row["proxy__provider__name"] or ""
        proxy = MonthEndProxy(proxy_id=row["proxy_id"], name=row["proxy__name"], provider=provider, **totals_of(row))
        retval.append(proxy)
    return retval


def build_month_end_report(month: date, account: Optional[Account]) -> MonthEndReport:
    """
    The month-end report of one account, or of the whole platform.

    :param month: The month's first day.
    :param account: The account, or None for the whole platform.
    :returns: The report.
    """
    end = last_day_of_month(month)
    records = month_records(month, account)
    overall = records.aggregate(**sums())
    account_id: Optional[int] = None
    account_name = ALL_ACCOUNTS
    accounts: list[ProxyUsageAccount] = []
    if account is None:
        accounts = report_accounts(records)
    else:
        account_id = account.pk
        account_name = str(account.company_name)
    report = MonthEndReport(
        month=month,
        end=end,
        account_id=account_id,
        account_name=account_name,
        generated_at=timezone.now(),
        totals=ProxyUsageTotals(**totals_of(overall)),
        proxies=report_proxies(records),
        days=report_periods(records, "day", month, end),
        accounts=accounts,
        users=report_users(records),
        api_keys=report_api_keys(records),
        models=report_models(records),
        paths=report_paths(records),
        statuses=report_statuses(records),
    )
    return report
