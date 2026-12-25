"""Test the contract of the web console's app storage api."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.backoffice.storage import contract
from smarter.apps.backoffice.storage.management.commands import (
    export_app_storage_schema,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestContract(SmarterTestBase):
    """The console generates its types from the committed schema."""

    def test_the_committed_schema_is_current(self):
        """Run ``make app-storage-contract`` when this fails."""
        self.assertEqual(contract.SCHEMA_PATH.read_text(encoding="utf-8"), contract.contract_schema_json())

    def test_export(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schema.json"
            with patch.object(export_app_storage_schema, "SCHEMA_PATH", path):
                call_command("export_app_storage_schema")
            self.assertEqual(path.read_text(encoding="utf-8"), contract.contract_schema_json())

    def test_a_logged_login_hides_its_password(self):
        login = contract.DatabaseLogin(hostname="h", port=1, database="d", username="u", password="open sesame")
        self.assertNotIn("sesame", repr(login))
