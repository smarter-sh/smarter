"""
Email the Proxies' month-end usage report to its distribution lists, as one PDF attachment.

:func:`deliver_month_end_reports` sends a month's report to every active
:class:`~smarter.apps.backoffice.proxy.models.ProxyReportDistributionList`, or to one list by name. Each list receives
the report of its account, or of the whole platform if it has none, built by
:func:`~smarter.apps.backoffice.proxy.reports.month_end.build_month_end_report` and laid out by
:func:`~smarter.apps.backoffice.proxy.reports.month_end_pdf.render_pdf`, once per account however many lists share it.

A list receives each month once: it remembers the last month that it received
(:attr:`~smarter.apps.backoffice.proxy.models.ProxyReportDistributionList.last_sent_month`), and is skipped for that
month unless ``force`` is set. So the Celery Beat task, and the ``send_month_end_reports`` management command, may run
again after a failure without sending anyone a second copy.

The email is sent with :data:`~smarter.apps.core.infrastructure.services.infrastructure` ``.email``, without a blind
copy to the platform's admin. Recipients' addresses are never logged.
"""

import html
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Optional

from django.db.models import QuerySet
from django.utils.text import slugify

from smarter.apps.backoffice.proxy.models import ProxyReportDistributionList
from smarter.apps.core.account.models import Account
from smarter.apps.core.infrastructure.services import EmailAttachment, infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .month_end import (
    MonthEndReport,
    build_month_end_report,
    format_cost,
    format_count,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

PDF_CONTENT_TYPE = "application/pdf"
"""The content type of the email's attachment."""


class MonthEndOutcome(str, Enum):
    """
    What became of one list's report.

    The ``send_month_end_reports`` command prints the value.
    """

    SENT = "sent"
    """The report was emailed to the list."""

    ALREADY_SENT = "already sent"
    """The list received the month's report before, so it was skipped."""

    NO_RECIPIENTS = "no recipients"
    """The list has no recipients, so nothing was sent."""

    NOT_SENT = "not sent"
    """The email could not be sent."""

    DRY_RUN = "dry run"
    """A dry run: the report would have been sent."""


@dataclass
class MonthEndDelivery:
    """
    What became of one list's report.

    :param list_name: The distribution list's name.
    :param outcome: What became of the report.
    :param recipients: How many addresses the list has.
    :param filename: The PDF's file name, or an empty string if no report was built.
    """

    list_name: str
    outcome: MonthEndOutcome
    recipients: int
    filename: str = ""


@dataclass
class MonthEndPackage:
    """
    One account's report, or the whole platform's, and its PDF.

    :param report: The report.
    :param pdf: The report as a PDF.
    """

    report: MonthEndReport
    pdf: bytes


def distribution_lists(name: Optional[str]) -> QuerySet[ProxyReportDistributionList]:
    """
    Return the lists that receive the report: every active list, or the one named, active or not.

    :param name: A list's name, or None for every active list.
    :returns: The lists, by name.
    :raises ProxyReportDistributionList.DoesNotExist: if no list has the name.
    """
    lists = ProxyReportDistributionList.objects.select_related("account").order_by("name")
    if name is None:
        active = lists.filter(is_active=True)
        return active
    named = lists.filter(name=name)
    if not named.exists():
        raise ProxyReportDistributionList.DoesNotExist(f"No Proxy report distribution list is named {name}.")
    return named


def attachment_filename(distribution_list: ProxyReportDistributionList, month: date) -> str:
    """
    Return the PDF's file name, e.g. ``proxy-usage-2026-11-finance.pdf``.

    :param distribution_list: The list.
    :param month: The month's first day.
    :returns: The file name.
    """
    slug = slugify(str(distribution_list.name)) or "report"
    retval = f"proxy-usage-{month:%Y-%m}-{slug}.pdf"
    return retval


def email_subject(report: MonthEndReport) -> str:
    """
    Return the email's subject, e.g. ``[platform.example.com] Proxy usage, November 2026: All accounts``.

    :param report: The report.
    :returns: The subject.
    """
    platform = smarter_settings.environment_platform_domain
    retval = f"[{platform}] {report.title}: {report.account_name}"
    return retval


def email_body(report: MonthEndReport, filename: str) -> str:
    """
    Return the email's HTML body: the month's totals, and the name of the attached PDF.

    :param report: The report.
    :param filename: The PDF's file name.
    :returns: The body.
    """
    totals = report.totals
    rows = [
        ("Requests", format_count(totals.requests)),
        ("Errors", format_count(totals.errors)),
        ("Total tokens", format_count(totals.total_tokens)),
        ("Cost (USD)", format_cost(totals.cost)),
        ("Proxies used", format_count(len(report.proxies))),
        ("Users", format_count(len(report.users))),
    ]
    cells = ""
    for label, value in rows:
        cells += (
            f'<tr><td style="padding:4px 16px 4px 0">{html.escape(label)}</td>'
            f'<td style="padding:4px 0;text-align:right"><strong>{html.escape(value)}</strong></td></tr>'
        )
    title = html.escape(report.title)
    account_name = html.escape(report.account_name)
    retval = (
        f"<p><strong>{title}</strong>: {account_name}</p>"
        f"<table>{cells}</table>"
        f"<p>The whole report, by Proxy, day, user, Smarter API key, model, path and error, is attached as "
        f"{html.escape(filename)}.</p>"
        f"<p>You receive this report because you are on a Proxy report distribution list of "
        f"{html.escape(smarter_settings.environment_platform_domain)}.</p>"
    )
    return retval


def build_package(month: date, account: Optional[Account]) -> MonthEndPackage:
    """
    Build the month's report of one account, or of the whole platform, and its PDF.

    :param month: The month's first day.
    :param account: The account, or None for the whole platform.
    :returns: The report and its PDF.
    """
    # fpdf2 imports numpy: import it only when a report is rendered, never when a worker starts (issue #1118).
    from .month_end_pdf import (  # pylint: disable=import-outside-toplevel
        render_pdf,
    )

    report = build_month_end_report(month, account)
    pdf = render_pdf(report)
    package = MonthEndPackage(report=report, pdf=pdf)
    return package


def package_of(
    packages: dict[Optional[int], MonthEndPackage], month: date, account: Optional[Account]
) -> MonthEndPackage:
    """
    Return the month's package of an account, or of the whole platform, built when it is first needed.

    :param packages: The packages built so far, by account id, None for the whole platform. Updated.
    :param month: The month's first day.
    :param account: The account, or None for the whole platform.
    :returns: The package.
    """
    account_id: Optional[int] = None
    if account is not None:
        account_id = account.pk
    package = packages.get(account_id)
    if package is None:
        package = build_package(month, account)
        packages[account_id] = package
    return package


def deliver_month_end_report(
    distribution_list: ProxyReportDistributionList,
    month: date,
    packages: dict[Optional[int], MonthEndPackage],
    force: bool = False,
    dry_run: bool = False,
) -> MonthEndDelivery:
    """
    Email one list its month's report, unless it already received it.

    The report is built only if the list is to receive it, or for a dry run, which shows that it can be built.

    :param distribution_list: The list.
    :param month: The month's first day.
    :param packages: The packages built so far, by account id, None for the whole platform. Updated.
    :param force: Send it even if the list already received it.
    :param dry_run: Build the report, but send nothing, and remember nothing.
    :returns: What became of it.
    """
    name = str(distribution_list.name)
    recipients = distribution_list.recipient_list
    filename = attachment_filename(distribution_list, month)
    if not recipients:
        logger.warning("Proxy report distribution list %s has no recipients. Nothing was sent.", name)
        return MonthEndDelivery(name, MonthEndOutcome.NO_RECIPIENTS, 0, filename)
    if distribution_list.was_sent(month) and not force:
        logger.debug("Proxy report distribution list %s already received the report of %s.", name, month)
        return MonthEndDelivery(name, MonthEndOutcome.ALREADY_SENT, len(recipients), filename)
    package = package_of(packages, month, distribution_list.account)
    if dry_run:
        logger.debug("dry run: would have sent the report of %s to list %s.", month, name)
        return MonthEndDelivery(name, MonthEndOutcome.DRY_RUN, len(recipients), filename)

    attachment = EmailAttachment(filename=filename, content=package.pdf, content_type=PDF_CONTENT_TYPE)
    sent = infrastructure.email.send_email(
        subject=email_subject(package.report),
        body=email_body(package.report, filename),
        to=recipients,
        html=True,
        bcc_admin=False,
        attachments=[attachment],
    )
    if not sent:
        logger.error("The report of %s could not be emailed to Proxy report distribution list %s.", month, name)
        return MonthEndDelivery(name, MonthEndOutcome.NOT_SENT, len(recipients), filename)

    distribution_list.last_sent_month = month
    distribution_list.save(update_fields=["last_sent_month", "updated_at"])
    logger.info(
        "emailed the report of %s to Proxy report distribution list %s: %d recipients, %d bytes.",
        month,
        name,
        len(recipients),
        len(package.pdf),
    )
    return MonthEndDelivery(name, MonthEndOutcome.SENT, len(recipients), filename)


def deliver_month_end_reports(
    month: date,
    name: Optional[str] = None,
    force: bool = False,
    dry_run: bool = False,
) -> list[MonthEndDelivery]:
    """
    Email a month's report to every active distribution list, or to the one named.

    Each report is built once per account, however many lists receive it, and only if a list is to receive it.

    :param month: The month's first day.
    :param name: A list's name, or None for every active list.
    :param force: Send it even to lists that already received it.
    :param dry_run: Build the reports, but send nothing, and remember nothing.
    :returns: What became of each list's report, by the list's name.
    :raises ProxyReportDistributionList.DoesNotExist: if ``name`` names no list.
    """
    packages: dict[Optional[int], MonthEndPackage] = {}
    deliveries: list[MonthEndDelivery] = []
    for distribution_list in distribution_lists(name):
        delivery = deliver_month_end_report(distribution_list, month, packages, force=force, dry_run=dry_run)
        deliveries.append(delivery)
    return deliveries
