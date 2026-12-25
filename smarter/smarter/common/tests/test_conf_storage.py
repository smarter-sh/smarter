"""Test the settings of the databases and files of users' apps."""

from smarter.common.conf.settings.storage import StorageSettings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestStorageSettings(SmarterTestBase):
    """Validate them as the environment gives them: as strings."""

    def test_defaults(self):
        settings = StorageSettings.model_validate({"app_storage_database_host": "", "app_storage_files_max_mb": ""})
        self.assertEqual(settings.app_storage_database_host, "")
        self.assertEqual(settings.app_storage_database_port, 0)
        self.assertEqual(settings.app_storage_database_default_mb, 1024)
        self.assertEqual(settings.app_storage_files_default_mb, 5120)
        self.assertEqual(settings.app_storage_files_max_mb, 51200)

    def test_values(self):
        values = {"app_storage_database_host": " db.example.com ", "app_storage_database_port": "3307"}
        settings = StorageSettings.model_validate(values)
        self.assertEqual(settings.app_storage_database_host, "db.example.com")
        self.assertEqual(settings.app_storage_database_port, 3307)

    def test_refused(self):
        for values in (
            {"app_storage_database_host": 5},
            {"app_storage_database_max_mb": "0"},
            {"app_storage_files_max_mb": "lots"},
            {"app_storage_database_default_mb": "2000", "app_storage_database_max_mb": "1000"},
        ):
            with self.assertRaises(SmarterConfigurationError):
                StorageSettings.model_validate(values)
