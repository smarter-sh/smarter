"""Write the JSON Schema of the Smarter Journal api contract."""

from smarter.apps.core.journal.contract.const import SCHEMA_PATH
from smarter.apps.core.journal.contract.schema import write_journal_contract_schema
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Django manage.py export_journal_contract_schema command.

    Writes the JSON Schema of the Smarter Journal api contract, generated from
    :mod:`smarter.apps.core.journal.contract.models`, to ``journal-contract.schema.json``, or to ``--output``.
    Run it after changing the models, and commit the file.
    """

    help = "Write the JSON Schema of the Smarter Journal api contract."

    def add_arguments(self, parser):
        """
        Add the ``--output`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--output", default=SCHEMA_PATH, help="The file to write.")

    def handle(self, *args, **options):
        """
        Write the schema file, and print its path.

        :param args: Unused.
        :param options: The command's options, including ``output``.
        """
        self.handle_begin()
        path = write_journal_contract_schema(options["output"])
        self.stdout.write(path)
        self.handle_completed_success(msg=f"Wrote the Smarter Journal api contract's JSON Schema to {path}")
