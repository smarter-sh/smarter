"""Test the ``export_interview_reports_schema`` management command, which writes the Interview reports api's JSON Schema."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COMMAND_MODULE = "smarter.apps.frontoffice.interview.management.commands.export_interview_reports_schema"


class TestExportInterviewReportsSchema(SmarterTestBase):
    """The ``export_interview_reports_schema`` command writes the contract's schema, and prints where."""

    def test_writes_the_schema(self):
        """The schema is written to the contract's path, here a temporary one, so the committed file is untouched."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "interview-reports.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_interview_reports_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
