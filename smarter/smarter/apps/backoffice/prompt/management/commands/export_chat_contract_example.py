"""
The ``export_chat_contract_example`` command, which writes an example of each model of the Smarter Chat api contract.

A test fails when the committed file differs from what this command writes.
"""

from smarter.apps.backoffice.prompt.contract.const import EXAMPLE_PATH
from smarter.apps.backoffice.prompt.contract.example import write_chat_contract_example
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write an example of each of the Smarter Chat api contract's models.

    The examples of :data:`smarter.apps.backoffice.prompt.contract.models.CONTRACT_MODELS` are generated from the
    contract's JSON Schema, and written to ``chat-contract.example.json``, or to ``--output``. Run the command after
    changing the models, and commit the file.
    """

    help = "Write an example JSON of each model of the Smarter Chat api contract."

    def add_arguments(self, parser):
        """
        Add the ``--output`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--output", default=EXAMPLE_PATH, help="The file to write.")

    def handle(self, *args, **options):
        """
        Write the examples of the Smarter Chat api contract, and print the file's path.

        :param args: Unused positional arguments.
        :param options: The command's options, with ``output``, the file to write.
        """
        self.handle_begin()
        path = write_chat_contract_example(options["output"])
        self.stdout.write(path)
        self.handle_completed_success(msg=f"Wrote the Smarter Chat api contract's examples to {path}")
