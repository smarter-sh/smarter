"""
``manage.py export_tool_call_approvals_schema``: write the JSON Schema of the web console's Approvals page.

Run it with ``make tool-call-approvals-contract`` after changing
:mod:`smarter.apps.backoffice.llmtool.approvals.contract`, and commit the file. The web console generates its TypeScript
types from it, and a test fails while it is out of date.
"""

from smarter.apps.backoffice.llmtool.approvals.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Write the JSON Schema, and print its path."""

    help = (
        "Write the JSON Schema of the web console's Approvals page api, from which the console generates its "
        "TypeScript types, to smarter/apps/backoffice/llmtool/approvals/tool-call-approvals.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the Approvals page api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
