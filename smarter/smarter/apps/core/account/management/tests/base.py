"""Provide the base class of the tests of the account app's management commands."""

from io import StringIO

from django.core.management import call_command
from django.utils.crypto import get_random_string

from smarter.apps.core.account.tests.mixins import TestAccountMixin


class CommandTestBase(TestAccountMixin):
    """
    Provide methods that run a management command and make unique names to the tests of the account app's commands.

    The account and the users come from :class:`~smarter.apps.core.account.tests.mixins.TestAccountMixin`.
    :meth:`run_command` runs a command in this process and returns what it printed, and an error of the command is
    raised as a ``CommandError``. A test that creates a row names it with :meth:`unique` and deletes it afterwards.
    """

    def run_command(self, command_name: str, *args, **options) -> str:
        """
        Run a management command, and return what it wrote to stdout and stderr together.

        :param command_name: The command, e.g. ``create_account``.
        :param args: The command's positional arguments.
        :param options: The command's options, by their name in Python, e.g. ``company_name``.
        :returns: The output.
        """
        out = StringIO()
        call_command(command_name, *args, stdout=out, stderr=out, **options)
        return out.getvalue()

    def unique(self, prefix: str = "test_cmd") -> str:
        """
        Return the prefix followed by eight random characters.

        :param prefix: The beginning of the name.
        :returns: The name, in lower case after the prefix.
        """
        return f"{prefix}_{get_random_string(8).lower()}"
