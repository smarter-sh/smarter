"""Write the JSON Schema of the web console's App Builder page api contract."""

from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Django manage.py export_app_builder_schema command."""

    help = (
        "Write the JSON Schema of the web console's App Builder page api, from which the console generates its "
        "TypeScript types, to smarter/apps/frontoffice/appbuilder/api/web/app-builder.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the App Builder page api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
