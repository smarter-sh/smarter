"""
The ``export_proxy_usage_schema`` command, which writes the JSON Schema of a Proxy's usage and history apis.

Run it after changing :mod:`smarter.apps.backoffice.proxy.api.web.reports.usage_contract`, and commit the file. A test
fails when the committed file is out of date.
"""

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write the JSON Schema of a Proxy's usage and history apis beside its models.

    The web console generates its TypeScript types from it.
    """

    help = (
        "Write the JSON Schema of a Proxy's usage api, from which the console generates its TypeScript types, to "
        "smarter/apps/backoffice/proxy/api/web/reports/proxy-usage.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the Proxy usage api's JSON Schema to ``SCHEMA_PATH``, and print its path.

        :param args: Unused.
        :param options: The parsed command line options.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
