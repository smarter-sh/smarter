"""Test the ``export_account_reports_schema`` management command, which writes the account reports API's JSON Schema."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.core.account.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COMMAND_MODULE = "smarter.apps.core.account.management.commands.export_account_reports_schema"


class TestExportAccountReportsSchema(SmarterTestBase):
    """
    Test that the command writes the contract's schema to its file, and prints the file's path.

    The path is patched with a temporary one, so the committed schema isn't changed.
    """

    def test_writes_the_schema(self):
        """The file has the schema of the contract's models."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "account-reports.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_account_reports_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
