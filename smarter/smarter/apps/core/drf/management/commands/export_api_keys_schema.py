"""
The ``manage.py export_api_keys_schema`` command, which tells the web console what API key JSON looks like.

The web console is written in TypeScript, in a repository of its own, and must know the exact fields of the API key
manager's requests and responses. The platform defines them as Pydantic models, in
:mod:`smarter.apps.core.drf.api.web.contract`. This command writes the models' JSON Schema to a file,
``api-keys.schema.json``, from which the console generates its types.

Run it after each change to one of those models, with ``make api-keys-contract``, which runs the command in the
platform's container and copies the file back to the repository. A test fails while the committed file is out of date.
"""

from smarter.apps.core.drf.api.web.contract import SCHEMA_PATH, contract_schema_json
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Writes the JSON Schema of the API key manager to its file: ``manage.py export_api_keys_schema``.

    A developer runs it, by way of ``make api-keys-contract``, after changing a model of
    :mod:`smarter.apps.core.drf.api.web.contract`. It overwrites the file at
    :data:`~smarter.apps.core.drf.api.web.contract.SCHEMA_PATH`, prints the path, and has no options.
    """

    help = (
        "Write the JSON Schema of the web console's API key manager api, from which the console generates its "
        "TypeScript types, to smarter/apps/core/drf/api/web/api-keys.schema.json."
    )

    def handle(self, *args, **options):
        """
        Write the schema to :data:`~smarter.apps.core.drf.api.web.contract.SCHEMA_PATH`, and print the path.

        :param args: Unused.
        :param options: The parsed command line options, which are unused.
        """
        self.handle_begin()
        SCHEMA_PATH.write_text(contract_schema_json(), encoding="utf-8")
        self.stdout.write(str(SCHEMA_PATH))
        self.handle_completed_success()
