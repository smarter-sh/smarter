"""
The ``export_llmclient_architecture_schema`` command, which writes the JSON Schema of an LLMClient's architecture.

Run it after changing :mod:`smarter.apps.backoffice.prompt.views.detailviews.architecture_contract`, and commit the
file. The web console generates its TypeScript types from it.
"""

from smarter.apps.backoffice.prompt.views.detailviews.architecture_contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """Write the architecture contract's JSON Schema beside its models."""

    help = (
        "Write the JSON Schema of an LLMClient's architecture, the tree of the SAM resources that it is built "
        "from, from which @smarter/llmclient-architecture generates its TypeScript types, to "
        "smarter/apps/backoffice/prompt/views/detailviews/llmclient-architecture.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the architecture contract's JSON Schema to ``SCHEMA_PATH``, and print the path.

        :param args: Unused positional arguments.
        :param options: Unused command options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
