"""
The ``export_journal_contract_schema`` command: writes the JSON Schema of the journal's API contract to a file.

The ``smarter`` command line and the SDKs read the platform's responses, and are developed in repositories of their own.
The SDKs test themselves against a copy of ``journal-contract.schema.json``, which describes the parts that every
journaled response has. The file is generated from the Pydantic models in
:mod:`smarter.apps.core.journal.contract.models`, and is committed to this repository. A test fails while it is out of
date.

Usage::

    python manage.py export_journal_contract_schema [--output <path>]

A developer runs it after changing one of the models, copies the file from the container to the repository, and commits
it. The command changes nothing else.
"""

from smarter.apps.core.journal.contract.const import SCHEMA_PATH
from smarter.apps.core.journal.contract.schema import write_journal_contract_schema
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Writes ``journal-contract.schema.json``, for a developer who has changed the journal's contract.

    :func:`~smarter.apps.core.journal.contract.schema.write_journal_contract_schema` generates the schema and writes the
    file. The command prints the path.

    **Parameters**

    - ``--output``: the file to write. The default is the committed file, beside
      :mod:`smarter.apps.core.journal.contract.schema`. An existing file is replaced.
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
        :param options: The parsed options, of which ``output`` is the file to write.
        """
        self.handle_begin()
        path = write_journal_contract_schema(options["output"])
        self.stdout.write(path)
        self.handle_completed_success(msg=f"Wrote the Smarter Journal api contract's JSON Schema to {path}")
