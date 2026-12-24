"""
Test the web console api of the cli's usage reports, :mod:`smarter.apps.backoffice.api.web.cli.reports`: its urls, views,.

contract and schema, and the command that exports the schema.
"""

import io
import tempfile
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import Client

from smarter.apps.backoffice.api.web.cli.reports.contract import (
    SCHEMA_PATH,
    CliHistoryPage,
    CliHistoryQuery,
    CliUsageQuery,
    CliUsageReport,
    contract_schema,
    contract_schema_json,
)
from smarter.apps.backoffice.api.web.cli.reports.urls import (
    CliReportsApiWebReverseNames as Names,
)
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase

from .test_reports import CliReportsTestBase

COMMAND_MODULE = "smarter.apps.backoffice.api.management.commands.export_cli_usage_schema"


def url(name: str) -> str:
    """A cli report's url."""
    retval = reverse(f"{Names.namespace}:{name}")
    return retval


class TestCliReportsApi(CliReportsTestBase):
    """The reports, as the web console calls them."""

    def client_for(self, user) -> Client:
        """A client signed in as the user."""
        client = Client()
        client.force_login(user)
        self.addCleanup(client.logout)
        return client

    def test_urls(self):
        self.assertEqual(url(Names.usage), "/api/web/cli/reports/usage/")
        self.assertEqual(url(Names.history), "/api/web/cli/reports/history/")

    def test_usage(self):
        client = self.client_for(self.staff_user)
        response = client.get(url(Names.usage), {"start": "2034-05-01", "end": "2034-05-31", "granularity": "week"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        report = CliUsageReport.model_validate(response.json())
        self.assertEqual((report.scope, report.granularity, report.totals.requests), ("account", "week", 5))
        self.assertIn("apiKeys", response.json())
        response = client.get(url(Names.usage), {"start": "2034-05-01", "end": "2034-05-31", "thing": "Secret"})
        self.assertEqual(response.json()["totals"]["requests"], 2, "its account's Secret commands")

    def test_history(self):
        client = self.client_for(self.non_admin_user)
        response = client.get(url(Names.history), {"limit": "2", "errorsOnly": "true"})
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        page = CliHistoryPage.model_validate(response.json())
        self.assertEqual(page.scope, "own")
        self.assertEqual([entry.status for entry in page.entries], [404])
        self.assertIn("nextCursor", response.json())

    def test_invalid_queries(self):
        client = self.client_for(self.staff_user)
        cases = (
            (Names.usage, {"granularity": "decade"}),
            (Names.usage, {"start": "2034-05-31", "end": "2034-05-01"}),
            (Names.usage, {"apiKey": "not-a-uuid"}),
            (Names.history, {"before": "not-a-cursor"}),
            (Names.history, {"limit": "0"}),
        )
        for name, query in cases:
            with self.subTest(name=name, query=query):
                response = client.get(url(name), query)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertIn("error", response.json())

    def test_anonymous(self):
        response = Client().get(url(Names.usage))
        self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN))


class TestCliUsageContract(SmarterTestBase):
    """The contract's JSON, its committed schema, and the command that writes it."""

    def test_schema_is_current(self):
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(committed),
            contract_schema(),
            "cli-usage.schema.json is out of date. Run `make cli-usage-contract`, and commit it.",
        )
        self.assertEqual(contract_schema_json(), committed)

    def test_schema_definitions(self):
        definitions = contract_schema()["$defs"]
        for name in ("CliUsageReport", "CliUsageQuery", "CliHistoryPage", "CliHistoryQuery", "CliUsageResource"):
            self.assertIn(name, definitions)
        report = definitions["CliUsageReport"]
        self.assertIn("apiKeys", report["required"])
        self.assertFalse(report["additionalProperties"])

    def test_json_is_camel_case(self):
        properties = CliUsageReport.model_json_schema(mode="serialization")["properties"]
        self.assertIn("apiKeys", properties)
        self.assertEqual(CliUsageQuery.model_validate({"apiKey": "none"}).api_key, "none")
        query = CliHistoryQuery.model_validate({"errorsOnly": "true", "changesOnly": "true"})
        self.assertTrue(query.errors_only and query.changes_only)

    def test_export_command(self):
        """The command writes the schema, here to a temporary path, so the committed file is untouched."""
        committed = SCHEMA_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cli-usage.schema.json"
            output = io.StringIO()
            with patch(f"{COMMAND_MODULE}.SCHEMA_PATH", path):
                call_command("export_cli_usage_schema", stdout=output)
            written = path.read_text(encoding="utf-8")
        self.assertEqual(written, contract_schema_json())
        self.assertIn(str(path), output.getvalue())
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), committed)
