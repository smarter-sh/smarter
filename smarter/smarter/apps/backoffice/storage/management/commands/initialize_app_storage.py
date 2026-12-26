"""
Initialize the database server that hosts app databases (ADR-054).

The command connects as the server's administrator, and installs the stored procedures with which Smarter manages app
databases, together with a dedicated account whose only privilege is to execute them. ``manage.py initialize_platform``
runs it.
"""

from smarter.apps.backoffice.storage.exceptions import AppStorageError
from smarter.apps.backoffice.storage.server import install
from smarter.common.conf import smarter_settings
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    The ``manage.py initialize_app_storage`` command.

    The command is idempotent, and does not modify existing app databases.
    """

    help = "Set up the database server for the databases of users' apps."

    def handle(self, *args, **options):
        """
        Install the stored procedures, and the account that executes them.

        The command fails if ``SMARTER_SUBSYSTEM_SQL_ROOT_PASSWORD`` is not set, or if the database server rejects a
        statement.

        :param args: Unused.
        :param options: The parsed command-line options, which are unused.
        """
        self.handle_begin()
        password = smarter_settings.subsystem_sql_root_password
        if password is None:
            message = "SMARTER_SUBSYSTEM_SQL_ROOT_PASSWORD is not set, so apps can't have databases."
            self.handle_completed_failure(AppStorageError(message), message)
            return
        try:
            install(smarter_settings.subsystem_sql_root_username, password.get_secret_value())
        except AppStorageError as e:
            self.handle_completed_failure(e, str(e))
            return
        self.handle_completed_success()
