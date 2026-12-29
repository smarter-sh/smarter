"""The model of the email distribution lists that receive the Proxies' month-end usage report."""

import re
from datetime import date
from typing import Optional

from django.core.exceptions import ValidationError
from django.db import models

from smarter.apps.core.account.models import Account
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.validators import SmarterValidator

ADMIN_LIST_NAME = "smarter-admin"
"""The name of the list that a new platform starts with: the whole platform's report, to the platform's admin."""

RECIPIENT_SEPARATORS = re.compile(r"[\s,;]+")
"""
What separates the addresses of :attr:`ProxyReportDistributionList.recipients`.

It is one or more new lines, spaces, commas or semicolons.
"""


def split_recipients(text: str) -> list[str]:
    """
    Split a list of recipients into its addresses, in order, without blanks or repeats.

    :param text: The addresses, one per line, or separated by spaces, commas or semicolons.
    :returns: The addresses, as they were written.
    """
    retval: list[str] = []
    seen: set[str] = set()
    for address in RECIPIENT_SEPARATORS.split(text):
        if not address:
            continue
        key = address.lower()
        if key in seen:
            continue
        seen.add(key)
        retval.append(address)
    return retval


class ProxyReportDistributionList(TimestampedModel):
    """
    An email distribution list for the Proxies' month-end usage report.

    On the 1st of each month, Celery Beat runs
    :func:`~smarter.apps.backoffice.proxy.tasks.reports.month_end.send_month_end_reports`, which emails each active list
    one PDF: the usage of every Proxy in the month that just ended
    (:mod:`smarter.apps.backoffice.proxy.reports.month_end`). The ``send_month_end_reports`` management command does the
    same on demand.

    A list with an account receives that account's usage only. A list without one receives the usage of the whole
    platform, every account included, so only a superuser manages these lists, in the Django admin.

    :attr:`last_sent_month` makes sending idempotent: a list receives each month's report once, however often the task
    or the command runs, unless the command is told to send it again.
    """

    name = models.CharField(max_length=255, unique=True, help_text="The list's name, e.g. finance.")
    description = models.TextField(blank=True, default="")
    account = models.ForeignKey(
        Account,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="Only this account's usage. Empty: the whole platform's usage, every account included.",
    )
    recipients = models.TextField(
        help_text="The recipients' email addresses, one per line, or separated by commas.",
    )
    is_active = models.BooleanField(default=True, help_text="Inactive lists receive nothing.")
    last_sent_month = models.DateField(
        null=True,
        blank=True,
        help_text="The first day of the last month whose report this list received.",
    )

    class Meta:
        verbose_name = "Proxy report distribution list"
        verbose_name_plural = "Proxy report distribution lists"

    def __str__(self) -> str:
        """
        Return the list's name.

        :returns: The name.
        """
        return str(self.name)

    @property
    def recipient_list(self) -> list[str]:
        """
        Return the recipients' addresses, in order, without blanks or repeats.

        :returns: The addresses, which are personal data, so they never belong in a log entry.
        """
        return split_recipients(str(self.recipients))

    def clean(self) -> None:
        """
        Check that the list has at least one recipient, and that every address is valid.

        :raises ValidationError: if it has none, or an address is invalid.
        """
        super().clean()
        addresses = self.recipient_list
        if not addresses:
            raise ValidationError({"recipients": "Add at least one email address."})
        invalid: list[str] = []
        for address in addresses:
            if not SmarterValidator.is_valid_email(address):
                invalid.append(address)
        if invalid:
            raise ValidationError({"recipients": "Not a valid email address: " + ", ".join(invalid)})

    def was_sent(self, month: date) -> bool:
        """
        Return whether this list already received a month's report, or a later one.

        :param month: The month's first day.
        :returns: True if it did.
        """
        last_sent: Optional[date] = self.last_sent_month
        if last_sent is None:
            return False
        return last_sent >= month


def seed_admin_distribution_list(admin_email: str) -> Optional[ProxyReportDistributionList]:
    """
    Give a new platform its first distribution list: the whole platform's report, to the platform's admin.

    ``initialize_platform`` calls it, through ``initialize_proxy_report_lists``, on every deployment, so it creates
    the list only while there are no lists at all: a list that a superuser changed or deleted stays as they left it.

    :param admin_email: The platform's admin's email address, ``smarter_settings.platform_email_admin``.
    :returns: The list it created, or None if there already were lists.
    :raises ValidationError: if the address is not a valid email address.
    """
    if ProxyReportDistributionList.objects.exists():
        return None
    distribution_list = ProxyReportDistributionList(
        name=ADMIN_LIST_NAME,
        description="The whole platform's month-end Proxy usage report, to the platform's admin.",
        recipients=admin_email,
    )
    distribution_list.clean()
    distribution_list.save()
    return distribution_list
