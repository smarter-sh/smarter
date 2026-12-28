"""
``manage.py export_extension_list_schema``: write the JSON Schema of the LLMTool list's Extensions tab.

Run it with ``make llmtool-list-contract`` after changing
:mod:`smarter.apps.backoffice.llmtool.views.listview.contract`, and commit the file. The web console generates its
TypeScript types from it, and a test fails while it is out of date.
"""

from smarter.apps.backoffice.llmtool.views.listview.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Write the JSON Schema, and print its path."""

    help = (
        "Write the JSON Schema of the LLMTool list's read-only Extensions tab api, from which "
        "@smarter/llmtool-list generates its TypeScript types, to "
        "smarter/apps/backoffice/llmtool/views/listview/extension-list.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the Extensions tab api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
