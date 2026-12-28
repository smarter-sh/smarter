"""
``manage.py export_llmhost_reports_schema``: write the JSON Schema of the web console's LLMHosts report.

Run it with ``make llmhost-reports-contract`` after changing
:mod:`smarter.apps.backoffice.llmhost.api.web.reports.contract`, and commit the file. The console generates its
TypeScript types from it, and a test fails while it is out of date.
"""

from smarter.apps.backoffice.llmhost.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write ``llmhost-reports.schema.json``, beside the models that it describes.

    It takes no options, and prints the path that it wrote.
    """

    help = (
        "Write the JSON Schema of the LLMHost reports api, from which the console generates its TypeScript types, to "
        "smarter/apps/backoffice/llmhost/api/web/reports/llmhost-reports.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the LLMHost reports api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
