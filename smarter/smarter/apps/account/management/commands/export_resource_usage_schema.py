"""Write the JSON Schema of the web console's resource usage api contract."""

from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.reports.engine.contract import SCHEMA_PATH, contract_schema_json


class Command(SmarterCommand):
    """Django manage.py export_resource_usage_schema command."""

    help = (
        "Write the JSON Schema of the usage reports of LLMClients, API keys, CustomDomains, Extensions, LLM tools and "
        "MCPClients, from which the console generates its TypeScript types, to "
        "smarter/lib/reports/engine/resource-usage.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the resource usage api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
