"""Write the JSON Schema of the web console's guardrail reports api contract."""

from smarter.apps.backoffice.guardrail.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Django manage.py export_guardrail_reports_schema command."""

    help = (
        "Write the JSON Schema of the guardrail reports api, from which the console generates its TypeScript types, to "
        "smarter/apps/backoffice/guardrail/api/web/reports/guardrail-reports.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the guardrail reports api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
