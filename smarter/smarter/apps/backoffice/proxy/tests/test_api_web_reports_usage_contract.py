"""Tests of smarter.apps.backoffice.proxy.api.web.reports.usage_contract: the Proxy usage api's models and schema."""

import io

from django.core.management import call_command

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    SCHEMA_PATH,
    ProxyUsageQuery,
    ProxyUsageReport,
    contract_schema,
    contract_schema_json,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestProxyUsageContract(SmarterTestBase):
    """Test the contract's JSON, and that its committed schema is current."""

    def test_schema_is_current(self):
        """The committed schema is the models' schema."""
        self.assertEqual(
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8")),
            contract_schema(),
            "proxy-usage.schema.json is out of date. Run `make proxy-usage-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_schema_definitions(self):
        """The schema has the report and the query, with every field of the report required."""
        definitions = contract_schema()["$defs"]
        for name in ("ProxyUsageReport", "ProxyUsagePeriod", "ProxyUsageUser", "ProxyUsageApiKey", "ProxyUsageQuery"):
            self.assertIn(name, definitions)
        report = definitions["ProxyUsageReport"]
        self.assertIn("apiKeys", report["required"])
        self.assertFalse(report["additionalProperties"])

    def test_json_is_camel_case(self):
        self.assertIn("apiKeys", ProxyUsageReport.model_json_schema(mode="serialization")["properties"])
        self.assertEqual(ProxyUsageQuery.model_validate({"apiKey": "none"}).api_key, "none")

    def test_export_command(self):
        output = io.StringIO()
        call_command("export_proxy_usage_schema", stdout=output)
        self.assertIn("proxy-usage.schema.json", output.getvalue())
