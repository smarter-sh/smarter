"""
Exporting the contract: how the web console learns the format of the API of App Builder's page.

The web console is written in TypeScript, in a repository of its own. It generates its types from the JSON Schema that
this command exports from the Pydantic models in :mod:`smarter.apps.frontoffice.appbuilder.api.web.contract`.

After you change a model, run ``make app-builder-contract``, which runs the command in the ``smarter-api`` container,
and copies the schema into the repository. A unit test fails if the committed schema is out of date.
"""

from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    The ``manage.py export_app_builder_schema`` command, which writes ``app-builder.schema.json``.

    The command has no options of its own. It prints the path of the file that it wrote.
    """

    help = (
        "Write the JSON Schema of the web console's App Builder page api, from which the console generates its "
        "TypeScript types, to smarter/apps/frontoffice/appbuilder/api/web/app-builder.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the JSON Schema to ``SCHEMA_PATH``, and print the path.

        :param args: Unused.
        :param options: The parsed command-line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
