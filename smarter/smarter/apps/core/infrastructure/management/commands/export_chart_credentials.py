"""
The ``export_chart_credentials`` command: how the Helm chart learns which pods may hold each credential (ADR-038).

Each kind of pod receives only the credentials that it needs. The settings declare this for every credential, in its
``HeldBy``. The Helm chart cannot read Python, so this command writes the declarations to a JSON file, from which the
chart builds each pod's Secret.

Run ``make chart-credentials`` after adding a credential, or changing which pods hold one. It runs the command in the
``smarter-api`` container, and copies the file into the Helm chart. Commit both copies: a test fails if either is out of
date.
"""

from smarter.common.conf.credentials import (
    CHART_CREDENTIALS_PATH,
    write_chart_credentials,
)
from smarter.common.conf.settings import Settings
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Write the map of each credential to the kinds of pod that may hold it.

    ``make chart-credentials`` runs the command. The map contains the environment variables of each credential setting,
    and the kinds of pod that its ``HeldBy`` names. It contains no values, so it can be committed. The file is
    :data:`smarter.common.conf.credentials.CHART_CREDENTIALS_PATH`, unless ``--output`` names another.
    """

    help = "Write the map of each credential to the kinds of pod that hold it, for the Helm chart."

    def add_arguments(self, parser):
        """
        Add the ``--output`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--output", default=CHART_CREDENTIALS_PATH, help="The file to write.")

    def handle(self, *args, **options):
        """
        Write the file, and print its path.

        :param args: Unused.
        :param options: The command's options. ``output`` is the path of the file.
        """
        self.handle_begin()
        path = write_chart_credentials(Settings, options["output"])
        self.stdout.write(path)
        self.handle_completed_success(msg=f"Wrote the credentials of each kind of pod: {path}")
