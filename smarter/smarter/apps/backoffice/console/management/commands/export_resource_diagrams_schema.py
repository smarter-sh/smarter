"""
``manage.py export_resource_diagrams_schema``: write the JSON Schema of the web console's diagrams.

Run it with ``make resource-diagrams-contract`` after changing :mod:`smarter.apps.backoffice.console.diagrams.contract`,
and commit the file. The console generates its TypeScript types from it, and a test fails while it is out of date.
"""

from smarter.apps.backoffice.console.diagrams.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write ``resource-diagrams.schema.json``, beside the models that it describes.

    It takes no options, and prints the path that it wrote.
    """

    help = (
        "Write the JSON Schema of the web console's diagrams of a resource (what happens to a prompt, which budget "
        "stops it first, and what a change reaches), from which @smarter/common generates its TypeScript types, to "
        "smarter/apps/backoffice/console/diagrams/resource-diagrams.schema.json."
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
