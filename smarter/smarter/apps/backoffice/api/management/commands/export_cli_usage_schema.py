"""Write the JSON Schema of the web console's cli usage api contract."""

from smarter.apps.backoffice.api.web.cli.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Django manage.py export_cli_usage_schema command."""

    help = (
        "Write the JSON Schema of the Smarter cli's usage reports, from which the console generates its TypeScript "
        "types, to smarter/apps/backoffice/api/web/cli/reports/cli-usage.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the cli usage api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
