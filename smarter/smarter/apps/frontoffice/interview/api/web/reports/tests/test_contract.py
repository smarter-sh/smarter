"""Test the Interview reports' contract: :mod:`smarter.apps.frontoffice.interview.api.web.reports.contract`."""

from smarter.apps.frontoffice.interview.api.web.reports.contract import (
    SCHEMA_ID,
    SCHEMA_PATH,
    contract_schema,
    contract_schema_json,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestInterviewReportsContract(SmarterTestBase):
    """The contract's JSON Schema, and that the committed one is current."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            contract_schema_json(),
            committed,
            "interview-reports.schema.json is out of date. Run `make interview-reports-contract`, and commit it.",
        )

    def test_schema(self):
        schema = contract_schema()
        self.assertEqual(schema["$id"], SCHEMA_ID)
        for name in ("InterviewReport", "InterviewRunsPage", "InterviewReportQuery", "InterviewRunsQuery"):
            self.assertIn(name, schema["$defs"])
