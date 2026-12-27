"""
The ``get_accounts`` command: prints the platform's accounts.

An operator uses it to look up an account, for example to find the account number that ``create_user`` requires.

**Command line**

::

    python manage.py get_accounts [<name_spec>]

- ``name_spec``: a regular expression that filters the accounts by name. The name is the account's resource name, not
  its company name. If it is omitted, the command prints all accounts.

The output is the string representation of the serialized accounts, as
:class:`~smarter.apps.core.account.serializers.AccountSerializer` returns them. For example, this prints the accounts
whose name begins with ``example``::

    python manage.py get_accounts "^example"
"""

import re

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account
from smarter.apps.core.account.serializers import AccountSerializer
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Implements ``manage.py get_accounts``, which prints the accounts that match a regular expression.

    The database evaluates the expression (Django's ``regex`` lookup). :meth:`validate_regex` first checks it with
    Python's :mod:`re` module, so that a mistake produces a readable error instead of a database error.
    """

    def add_arguments(self, parser):
        """
        Define the command's argument.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "name_spec", type=str, nargs="?", default=None, help="A regular expression to filter account names."
        )

    def validate_regex(self, regex):
        """
        Return whether a string is a valid regular expression.

        :param regex: The regular expression.
        :returns: True if :func:`re.compile` accepts it.
        """
        try:
            re.compile(regex)
            return True
        except re.error:
            return False

    def handle(self, *args, **options):
        """
        Print the accounts.

        :param args: Unused.
        :param options: The parsed command-line options.
        :raises CommandError: If ``name_spec`` is not a valid regular expression.
        """
        self.handle_begin()

        name_spec = options["name_spec"]

        if name_spec:
            if self.validate_regex(regex=name_spec):
                accounts = Account.objects.filter(name__regex=name_spec)
            else:
                raise CommandError(f"{name_spec} is not a valid regular expression.")
        else:
            accounts = Account.objects.all()

        serializer = AccountSerializer(accounts, many=True)
        print(serializer.data)

        self.handle_completed_success()
