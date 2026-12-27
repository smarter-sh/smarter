"""
The ``export_account_reports_schema`` command: writes the JSON Schema of the web console's account reports API.

The console's TypeScript types are generated from this schema, so that they match the Pydantic models in
:mod:`smarter.apps.core.account.api.web.reports.contract`. The schema is committed to the repository as
``smarter/apps/core/account/api/web/reports/account-reports.schema.json``. After a change of the models, a developer
regenerates the file with ``make account-reports-contract``, which runs this command in the ``smarter-api`` container
and copies the file out of it.

**Command line**

::

    python manage.py export_account_reports_schema

The command has no options of its own.
"""

from smarter.apps.core.account.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Implements ``manage.py export_account_reports_schema``, which regenerates the committed JSON Schema.

    :meth:`handle` overwrites the file, without comparing it to the previous version. The change is then visible in git,
    where a reviewer can see whether it breaks the console.
    """

    help = (
        "Write the JSON Schema of the account reports api, from which the console generates its TypeScript types, to "
        "smarter/apps/core/account/api/web/reports/account-reports.schema.json."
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
