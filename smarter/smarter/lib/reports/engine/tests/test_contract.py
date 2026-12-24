"""Test :mod:`smarter.lib.reports.engine.contract`: the resource usage api's models, its schema, and its command."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command

from smarter.lib import json
from smarter.lib.reports.engine.contract import (
    SCHEMA_PATH,
    ResourceHistoryQuery,
    ResourceUsageQuery,
    ResourceUsageReport,
    contract_schema,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

COMMAND_MODULE = "smarter.apps.core.account.management.commands.export_resource_usage_schema"


class TestResourceUsageContract(SmarterTestBase):
    """The contract's JSON, and its committed schema."""

    def test_schema_is_current(self):
        """The committed schema is the models' schema."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed),
            contract_schema(),
            "resource-usage.schema.json is out of date. Run `make resource-usage-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), committed)

    def test_schema_definitions(self):
        """The schema has every report and query, with the report's fields required and no others allowed."""
        definitions = contract_schema()["$defs"]
        names = (
            "ResourceUsageReport",
            "ResourceUsageQuery",
            "ResourceHistoryPage",
            "ResourceHistoryQuery",
            "ResourceUsageSummary",
            "ResourceSummaryQuery",
            "ResourceUsageRelated",
            "ResourceUsageCommand",
        )
        for name in names:
            self.assertIn(name, definitions)
        report = definitions["ResourceUsageReport"]
        self.assertIn("apiKeys", report["required"])
        self.assertIn("resourceId", report["required"])
        self.assertFalse(report["additionalProperties"])

    def test_json_is_camel_case(self):
        properties = ResourceUsageReport.model_json_schema(mode="serialization")["properties"]
        self.assertIn("resourceName", properties)
        self.assertEqual(ResourceUsageQuery.model_validate({"apiKey": "none"}).api_key, "none")
        self.assertTrue(ResourceHistoryQuery.model_validate({"errorsOnly": "true"}).errors_only)

    def test_export_command(self):
        """The command writes the schema, here to a temporary path, so the committed file is untouched."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resource-usage.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_resource_usage_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
