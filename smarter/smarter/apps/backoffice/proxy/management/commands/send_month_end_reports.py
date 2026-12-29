"""
The ``send_month_end_reports`` command, which emails the Proxies' month-end usage report to its distribution lists.

Each active :class:`~smarter.apps.backoffice.proxy.models.ProxyReportDistributionList` receives the report of its
account, or of the whole platform if it has none, for the month that just ended, or for ``--month``. Celery Beat sends
the same reports on the 1st of each month
(:func:`~smarter.apps.backoffice.proxy.tasks.reports.month_end.send_month_end_reports`). A list receives each month
once: run the command again, and the lists that already received it are skipped, unless ``--force`` is given.

.. code-block:: console

    python manage.py send_month_end_reports
    python manage.py send_month_end_reports --month 2026-11 --list finance --force
    python manage.py send_month_end_reports --dry-run
"""

from datetime import date
from datetime import timezone as dt_timezone

from django.core.management.base import CommandError
from django.utils import timezone

from smarter.apps.backoffice.proxy.models import ProxyReportDistributionList
from smarter.apps.backoffice.proxy.reports.month_end import parse_month, previous_month
from smarter.apps.backoffice.proxy.reports.month_end_delivery import (
    MonthEndOutcome,
    deliver_month_end_reports,
)
from smarter.lib.django.management.base import SmarterCommand

FAILED_OUTCOMES = (MonthEndOutcome.NOT_SENT, MonthEndOutcome.NO_RECIPIENTS)
"""The outcomes that make the command fail."""


class Command(SmarterCommand):
    """Email the Proxies' month-end usage report, as a PDF, to its distribution lists."""

    help = (
        "Email the Proxies' month-end usage report, one PDF, to each active Proxy report distribution list: by "
        "default the month that just ended. A list that already received the month's report is skipped, unless "
        "--force is given."
    )

    def add_arguments(self, parser):
        """
        Add the command's options: the month, the list, --force and --dry-run.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--month", type=str, default="", help="The month, as YYYY-MM. By default, the month that just ended."
        )
        parser.add_argument(
            "--list",
            type=str,
            default="",
            help="Only the list with this name, active or not. By default, every active list.",
        )
        parser.add_argument(
            "--force", action="store_true", help="Send the report even to lists that already received it."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Build the reports, but send nothing, and remember nothing."
        )

    def month_of(self, text: str) -> date:
        """
        Return the month of ``--month``, or the month that just ended.

        :param text: ``--month``, or an empty string.
        :returns: The month's first day.
        :raises CommandError: if ``--month`` is not a month.
        """
        if not text:
            today = timezone.now().astimezone(dt_timezone.utc).date()
            retval = previous_month(today)
            return retval
        try:
            retval = parse_month(text)
        except ValueError as e:
            raise CommandError(f"--month must be a month, as YYYY-MM, e.g. 2026-11, not {text}.") from e
        return retval

    def handle(self, *args, **options):
        """
        Email the month's report to each list, and say what became of each one.

        :param args: Unused.
        :param options: The command's options, see :meth:`add_arguments`.
        """
        self.handle_begin()
        month = self.month_of(options["month"])
        name = options["list"] or None
        try:
            deliveries = deliver_month_end_reports(month, name=name, force=options["force"], dry_run=options["dry_run"])
        except ProxyReportDistributionList.DoesNotExist as e:
            self.handle_completed_failure(e, msg=str(e))
            return

        if not deliveries:
            self.stdout.write(self.style.WARNING("There are no active Proxy report distribution lists."))
        failed = 0
        for delivery in deliveries:
            line = (
                f"{delivery.list_name}: {delivery.outcome.value} ({delivery.recipients} recipients) {delivery.filename}"
            )
            if delivery.outcome in FAILED_OUTCOMES:
                failed += 1
                self.stdout.write(self.style.WARNING(line))
            else:
                self.stdout.write(self.style.SUCCESS(line))

        if failed:
            message = f"The report of {month:%Y-%m} could not be sent to {failed} of {len(deliveries)} lists."
            self.handle_completed_failure(CommandError(message), msg=message)
            return
        self.handle_completed_success()
