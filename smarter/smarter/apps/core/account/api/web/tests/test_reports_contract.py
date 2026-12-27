"""Test the models and JSON Schema of the reports API, ``smarter.apps.core.account.api.web.reports.contract``."""

from pydantic import ValidationError

from smarter.apps.core.account.api.web.reports.contract import (
    MAX_FILTER_LENGTH,
    SCHEMA_ID,
    SCHEMA_PATH,
    AccountChoicesQuery,
    AccountSummaryQuery,
    AccountUsersQuery,
    UserUsageTotals,
    contract_schema,
    contract_schema_json,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAccountReportsContract(SmarterTestBase):
    """
    Test the JSON of the account reports' models, and that the committed JSON Schema matches them.

    The schema is committed, so a model that changes without a new export of the schema fails here. The JSON is
    camelCase, and a filter has a maximum length. The tests use the models alone, without a request.
    """

    def test_schema_is_current(self):
        """The committed schema is the schema of the models."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed),
            contract_schema(),
            "account-reports.schema.json is out of date. Run `make account-reports-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), committed)

    def test_schema_header(self):
        schema = contract_schema()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(schema["$id"], SCHEMA_ID)
        self.assertTrue(SCHEMA_ID.endswith("account-reports.schema.json"))

    def test_schema_definitions(self):
        """The schema has the reports, their rows and the queries, and requires every field of a report."""
        definitions = contract_schema()["$defs"]
        names = (
            "AccountUsersReport",
            "AccountUsersBand",
            "AccountUser",
            "AccountChoices",
            "AccountChoice",
            "UserDetailReport",
            "UserUsageMonth",
            "OwnedResource",
            "UserUsageTotals",
            "AccountUsersQuery",
            "AccountChoicesQuery",
            "UserDetailQuery",
            "AccountSummaryReport",
            "AccountSummaryRow",
            "AccountSummaryQuery",
            "AccountDetailReport",
            "AccountDetailQuery",
            "AccountActivity",
            "LatencyReport",
            "LatencyTimes",
            "LatencyQuery",
            "SlowRequest",
            "ErrorsReport",
            "ErrorsQuery",
            "FailedRequestsPage",
            "FailedRequestsQuery",
            "ResourceCount",
            "ClassProgressReport",
            "ClassProgressQuery",
            "StudentProgress",
            "StudentProgressReport",
            "StudentProgressQuery",
            "StudentMilestone",
            "StudentFailure",
            "BudgetHistoryReport",
            "BudgetHistoryRow",
            "BudgetHistoryPeriod",
            "CredentialsReport",
            "CredentialRow",
        )
        for name in names:
            self.assertIn(name, definitions)
        report = definitions["AccountUsersReport"]
        self.assertIn("accounts", report["required"])
        self.assertFalse(report["additionalProperties"])
        user = definitions["AccountUser"]
        self.assertIn("lastLogin", user["required"])
        # a serialized default is still sent, so it is required in the response's schema.
        self.assertIn("cost", definitions["UserUsageTotals"]["required"])

    def test_json_is_camel_case(self):
        totals = UserUsageTotals(prompt_tokens=1, total_tokens=2)
        data = totals.to_json()
        self.assertEqual(data["promptTokens"], 1)
        self.assertEqual(data["totalTokens"], 2)
        self.assertNotIn("prompt_tokens", data)

    def test_filters_are_limited(self):
        """A filter longer than a company name is refused."""
        too_long = "x" * (MAX_FILTER_LENGTH + 1)
        with self.assertRaises(ValidationError):
            AccountUsersQuery(account=too_long)
        with self.assertRaises(ValidationError):
            AccountChoicesQuery(q=too_long)
        with self.assertRaises(ValidationError):
            AccountSummaryQuery(month="2026-13")
        self.assertEqual(AccountSummaryQuery(month="2026-01").month, "2026-01")
