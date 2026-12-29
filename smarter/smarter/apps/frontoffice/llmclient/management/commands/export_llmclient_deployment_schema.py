"""
The ``export_llmclient_deployment_schema`` command, which writes the JSON Schema of the page of a deployed LLMClient.

Run it after changing :mod:`smarter.apps.frontoffice.llmclient.views.deployment_contract`, and commit the file.
"""

from smarter.apps.frontoffice.llmclient.views.deployment_contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write the JSON Schema of an LLMClient's deployment page beside its models.

    The ``@smarter/llmclient-deployment`` package of the web console generates its TypeScript types from it.
    """

    help = (
        "Write the JSON Schema of an LLMClient's deployment page, from which @smarter/llmclient-deployment "
        "generates its TypeScript types, to smarter/apps/frontoffice/llmclient/views/llmclient-deployment.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the schema to ``SCHEMA_PATH``, and print the path.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options, which are ignored.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
