"""Test the ``export_experiment_report_schema`` command, which writes the A/B test report api's JSON Schema."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.apps.frontoffice.llmclient.api.web.experiments.contract import (
    SCHEMA_PATH,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COMMAND_MODULE = "smarter.apps.frontoffice.llmclient.management.commands.export_experiment_report_schema"


class TestExportExperimentReportSchema(SmarterTestBase):
    """The ``export_experiment_report_schema`` command writes the contract's schema, and prints where."""

    def test_writes_the_schema(self):
        """The schema is written to the contract's path, here a temporary one, so the committed file is untouched."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "experiment-report.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_experiment_report_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
