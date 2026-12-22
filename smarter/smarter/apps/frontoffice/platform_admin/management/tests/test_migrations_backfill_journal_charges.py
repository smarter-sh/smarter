"""Test the migrations_backfill_journal_charges management command."""

from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

from django.core.management.base import CommandError

from smarter.apps.core.account.management.tests.base import CommandTestBase
from smarter.apps.frontoffice.platform_admin.journal_backfill import (
    BackfillResult,
    JournalUsage,
    PlannedCharges,
)
from smarter.apps.frontoffice.platform_admin.management.commands import (
    migrations_backfill_journal_charges as command,
)

COMMAND = "smarter.apps.frontoffice.platform_admin.management.commands.migrations_backfill_journal_charges"


def planned(already_aggregated: bool, tokens: int, locators: int) -> PlannedCharges:
    """A planned entry with some tokens and resources."""
    usage = JournalUsage(model="gpt-6-luna", prompt_tokens=tokens, completion_tokens=0, total_tokens=tokens)
    return PlannedCharges(
        journal_key=f"key-{tokens}",
        created_at=datetime(2026, 12, 1, tzinfo=dt_timezone.utc),
        provider_name="openai",
        usage=usage,
        resource_locators=[f"resource-{index}" for index in range(locators)],
        already_aggregated=already_aggregated,
    )


class TestBackfillJournalCharges(CommandTestBase):
    """Test manage.py migrations_backfill_journal_charges, with its plan and its writes faked."""

    def result(self) -> BackfillResult:
        result = BackfillResult(entries=4)
        result.planned = [planned(True, 100, 4), planned(False, 30, 3)]
        result.skipped["already charged"] = 2
        return result

    def test_a_dry_run_creates_nothing(self):
        with (
            patch(f"{COMMAND}.plan_backfill", return_value=self.result()) as plan,
            patch(f"{COMMAND}.apply_backfill") as apply,
        ):
            output = self.run_command("migrations_backfill_journal_charges")
        plan.assert_called_once_with(None)
        apply.assert_not_called()
        self.assertIn("Prompt entries read: 4", output)
        self.assertIn("LLMClient prompts to attribute: 1 (100 tokens", output)
        self.assertIn("Passthrough prompts to charge: 1 (30 tokens", output)
        self.assertIn("Skipped, already charged: 2", output)
        self.assertIn("would create 7 charges", output)

    def test_apply(self):
        with (
            patch(f"{COMMAND}.plan_backfill", return_value=self.result()) as plan,
            patch(f"{COMMAND}.apply_backfill", return_value=7) as apply,
        ):
            output = self.run_command("migrations_backfill_journal_charges", "--since", "2026-12-01", "--apply")
        plan.assert_called_once_with(datetime(2026, 12, 1, tzinfo=dt_timezone.utc))
        self.assertTrue(apply.call_args.kwargs["count_in_totals"])
        self.assertIn("Created 7 charges.", output)

    def test_apply_attribution_only(self):
        with (
            patch(f"{COMMAND}.plan_backfill", return_value=self.result()),
            patch(f"{COMMAND}.apply_backfill", return_value=7) as apply,
        ):
            self.run_command("migrations_backfill_journal_charges", "--apply", "--attribution-only")
        self.assertFalse(apply.call_args.kwargs["count_in_totals"])

    def test_since_must_be_a_date(self):
        with self.assertRaises(CommandError):
            command.parse_since("December")
        self.assertIsNone(command.parse_since(None))
