"""
Set up the database server that holds the databases of its users' apps (ADR-054).

``manage.py initialize_platform`` runs it, as the database server's administrator. It installs the stored procedures
with which Smarter manages the apps' databases, and the account that may call them and do nothing else.
"""

from smarter.apps.backoffice.storage.exceptions import AppStorageError
from smarter.apps.backoffice.storage.server import install
from smarter.common.conf import smarter_settings
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Django manage.py initialize_app_storage command.

    It is safe to run again: the apps' databases are left as they are.
    """

    help = "Set up the database server for the databases of users' apps."

    def handle(self, *args, **options):
        """
        Install the procedures and the account.

        :param args: Unused.
        :param options: The parsed command line options.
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
