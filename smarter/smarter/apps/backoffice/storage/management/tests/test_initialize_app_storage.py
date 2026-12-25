"""Test the initialize_app_storage management command."""

from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.backoffice.storage import server
from smarter.apps.backoffice.storage.exceptions import AppStorageError
from smarter.lib.unittest.base_classes import SmarterTestBase

MODULE = "smarter.apps.backoffice.storage.management.commands.initialize_app_storage"


class TestInitializeAppStorage(SmarterTestBase):
    """Run the command, as initialize_platform does on every deployment."""

    def test_running_it_again_replaces_the_password(self):
        call_command("initialize_app_storage")
        first = server.storage_password()
        call_command("initialize_app_storage")
        self.assertNotEqual(server.storage_password(), first)
        self.assertIsInstance(server.database_sizes(), dict)

    def test_without_the_administrators_password(self):
        with patch(f"{MODULE}.smarter_settings") as settings, patch(f"{MODULE}.install") as install:
            settings.subsystem_sql_root_password = None
            with self.assertRaises(SystemExit):
                call_command("initialize_app_storage")
        install.assert_not_called()

    def test_a_server_that_refuses(self):
        with patch(f"{MODULE}.install", side_effect=AppStorageError("refused")):
            with self.assertRaises(SystemExit):
                call_command("initialize_app_storage")
