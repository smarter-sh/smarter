"""Test the ``export_provider_usage_schema`` management command, which writes the Provider usage api's JSON Schema."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COMMAND_MODULE = "smarter.apps.backoffice.provider.management.commands.export_provider_usage_schema"


class TestExportProviderUsageSchema(SmarterTestBase):
    """The command writes the contract's schema, and prints where."""

    def test_writes_the_schema(self):
        """The schema is written to the contract's path, here a temporary one, so the committed file is untouched."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "provider-usage.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_provider_usage_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
