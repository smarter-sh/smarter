"""
This module provides a Django management command to print out all external integrations that are currently configured in the system.

Classes
========
Command
    Implements the logic for the ``manage.py dump_integrations`` command.

Functionality
=============
- Prints details about each external integration configured in the project.
- Typically used for debugging, transparency, or audits of system integrations.

Usage Example
=============
    python manage.py dump_integrations
"""

import re

from django.core.management.base import CommandError

from smarter.apps.core.account.models import Account
from smarter.apps.core.account.serializers import AccountSerializer
from smarter.lib.django.management.base import SmarterCommand


# pylint: disable=E1101
class Command(SmarterCommand):
    """Django manage.py get_plugins command.

    This command is used to generate a JSON list of all accounts.
    """

    def add_arguments(self, parser):
        """Add arguments to the command."""
        parser.add_argument(
            "name_spec", type=str, nargs="?", default=None, help="A regular expression to filter account names."
        )

    def validate_regex(self, regex):
        """
        Whether a string is a valid regular expression.

        :param regex: The regular expression.
        :returns: True if :func:`re.compile` accepts it.
        """
        try:
            re.compile(regex)
            return True
        except re.error:
            return False

    def handle(self, *args, **options):
        """Generate a JSON list of all accounts."""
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
