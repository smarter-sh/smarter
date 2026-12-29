"""
The ``export_interview_reports_schema`` command, which writes the JSON Schema of the Interview reports api.

The web console generates its TypeScript types from the file. Run it, with ``make interview-reports-contract``, after a
change to :mod:`smarter.apps.frontoffice.interview.api.web.reports.contract`: a test fails while the committed schema is
out of date.
"""

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Write the JSON Schema of the Interview reports api to the file from which the web console generates its types."""

    help = (
        "Write the JSON Schema of the Interview reports api, from which the console generates its TypeScript types, to "
        "smarter/apps/frontoffice/interview/api/web/reports/interview-reports.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the Interview reports api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
