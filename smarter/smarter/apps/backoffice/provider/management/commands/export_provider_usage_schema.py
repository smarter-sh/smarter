"""
The ``export_provider_usage_schema`` management command: write the JSON Schema of the Provider usage api.

The web console's Provider usage report reads ``/api/web/provider/reports/usage/``, whose response is modeled in
:mod:`smarter.apps.backoffice.provider.api.web.reports.usage_contract`. This command writes that model's JSON Schema
to ``provider-usage.schema.json`` beside it, which is committed: smarter-console copies it and generates its
TypeScript types from it, and a test fails when the committed file is out of date. Run it in the smarter-api
container after changing the model.
"""

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Django manage.py export_provider_usage_schema command."""

    help = (
        "Write the JSON Schema of a Provider's usage api, from which the console generates its TypeScript types, to "
        "smarter/apps/backoffice/provider/api/web/reports/provider-usage.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the Provider usage api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
