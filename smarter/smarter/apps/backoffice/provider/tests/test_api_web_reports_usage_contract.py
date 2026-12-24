"""Test :mod:`smarter.apps.backoffice.provider.api.web.reports.usage_contract`: the Provider usage api's models and schema."""

from smarter.apps.backoffice.provider.api.web.reports.usage_contract import (
    SCHEMA_ID,
    SCHEMA_PATH,
    ProviderBilling,
    ProviderUsageQuery,
    ProviderUsageReport,
    contract_schema,
    contract_schema_json,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestProviderUsageContract(SmarterTestBase):
    """Test the contract's JSON, and that its committed schema is current."""

    def test_schema_is_current(self):
        """The committed schema is the models' schema."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed),
            contract_schema(),
            "provider-usage.schema.json is out of date. Run `make provider-usage-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), committed)

    def test_schema_header(self):
        schema = contract_schema()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(schema["$id"], SCHEMA_ID)
        self.assertTrue(SCHEMA_ID.endswith("provider-usage.schema.json"))

    def test_schema_definitions(self):
        """The schema has the report, its breakdowns, the billing and the query, every report field required."""
        definitions = contract_schema()["$defs"]
        names = (
            "ProviderUsageReport",
            "ProviderUsagePeriod",
            "ProviderUsageUser",
            "ProviderUsageApiKey",
            "ProviderUsageAccount",
            "ProviderUsageLlmModel",
            "ProviderUsageSource",
            "ProviderBilling",
            "ProviderBilledApiKey",
            "ProviderUsageQuery",
            "ModelCostsReport",
            "ModelCostRow",
            "ModelCostsQuery",
            "ModelCostDetailReport",
            "ModelCostDetailQuery",
            "ModelPrice",
        )
        for name in names:
            self.assertIn(name, definitions)
        report = definitions["ProviderUsageReport"]
        self.assertIn("apiKeys", report["required"])
        self.assertIn("billing", report["required"])
        self.assertFalse(report["additionalProperties"])
        billing = definitions["ProviderBilling"]
        # a serialized default is still sent, so it is required in the response's schema.
        self.assertIn("unrecordedCost", billing["required"])

    def test_json_is_camel_case(self):
        properties = ProviderUsageReport.model_json_schema(mode="serialization")["properties"]
        self.assertIn("apiKeys", properties)
        self.assertIn("providerName", properties)
        query = ProviderUsageQuery.model_validate({"apiKey": "none", "granularity": "week"})
        self.assertEqual(query.api_key, "none")
        self.assertEqual(query.granularity, "week")

    def test_billing_defaults(self):
        """A billing that could not be read has zero costs and no breakdowns."""
        billing = ProviderBilling(status="unsupported", message="no api", vendor="", fetched_at=None)
        data = billing.to_json()
        self.assertEqual(data["billedCost"], 0.0)
        self.assertEqual(data["apiKeys"], [])
        self.assertIsNone(data["fetchedAt"])
