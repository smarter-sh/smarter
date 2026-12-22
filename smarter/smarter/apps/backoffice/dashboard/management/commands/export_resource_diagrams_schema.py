"""Write the JSON Schema of the web console's resource diagrams' contract."""

from smarter.apps.backoffice.dashboard.diagrams.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Django manage.py export_resource_diagrams_schema command."""

    help = (
        "Write the JSON Schema of the web console's diagrams of a resource (what happens to a prompt, which budget "
        "stops it first, and what a change reaches), from which @smarter/common generates its TypeScript types, to "
        "smarter/apps/backoffice/dashboard/diagrams/resource-diagrams.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the diagrams' contract's JSON Schema to ``SCHEMA_PATH``, and print the path.

        :param args: Unused positional arguments.
        :param options: Unused command options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
