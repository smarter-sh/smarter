"""
Export the JSON Schema of the web console's app storage API contract.

The schema is generated from the Pydantic models in :mod:`smarter.apps.backoffice.storage.contract`. Run the command
after changing any of them, and commit the result.
"""

from smarter.apps.backoffice.storage.contract import SCHEMA_PATH, contract_schema_json
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """The ``manage.py export_app_storage_schema`` command."""

    help = (
        "Write the JSON Schema of the web console's app storage api, from which the console generates its TypeScript "
        "types, to smarter/apps/backoffice/storage/app-storage.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the JSON Schema to ``SCHEMA_PATH``, and print the path.

        :param args: Unused.
        :param options: The parsed command-line options, which are unused.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
