"""
ONE-OFF DATA MIGRATION: backfill the charges of journaled prompts that no usage report can attribute.

Tentatively deprecated in January 2028, and then removed with :mod:`smarter.apps.frontoffice.platform_admin.journal_backfill`, its
tests and its docs page: by then the journal entries it reads are past their retention.

See :mod:`smarter.apps.frontoffice.platform_admin.journal_backfill`. Without ``--apply`` it only reports what it would create.

Usage Example
=============
    python manage.py migrations_backfill_journal_charges
    python manage.py migrations_backfill_journal_charges --since 2026-12-01 --apply
"""

from datetime import datetime, time
from datetime import timezone as dt_timezone
from typing import Optional

from django.core.management.base import CommandError

from smarter.apps.frontoffice.platform_admin.journal_backfill import (
    BackfillResult,
    PlannedCharges,
    apply_backfill,
    plan_backfill,
)
from smarter.lib.django.management.base import SmarterCommand


def parse_since(value: Optional[str]) -> Optional[datetime]:
    """
    The first moment of a ``--since`` day, in UTC.

    :param value: A date, YYYY-MM-DD, or None.
    :returns: Its midnight in UTC, or None.
    :raises CommandError: if the value isn't a date.
    """
    if value is None:
        return None
    try:
        day = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as e:
        raise CommandError(f"--since must be a date, YYYY-MM-DD: {value}") from e
    retval = datetime.combine(day, time.min, tzinfo=dt_timezone.utc)
    return retval


def tokens_of(plans: list[PlannedCharges]) -> int:
    """
    The tokens of some planned entries.

    :param plans: The plans.
    :returns: Their total tokens.
    """
    retval = 0
    for plan in plans:
        retval += plan.usage.total_tokens
    return retval


# pylint: disable=E1101
class Command(SmarterCommand):
    """Create the missing charges of journaled prompts."""

    help = (
        "ONE-OFF DATA MIGRATION. Create the charges of the journaled prompts that have none that name their journal entry: LLMClient prompts "
        "from before their charges carried the entry's key, and the retired prompt passthrough's prompts, which were "
        "never charged. Reports what it would do unless --apply is given. Safe to run again."
    )

    def add_arguments(self, parser):
        """Add the command's arguments."""
        parser.add_argument(
            "--since",
            type=str,
            default=None,
            help="Only the prompts from this day on, YYYY-MM-DD, in UTC. By default, the whole journal.",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Create the charges. Without it, the command only reports what it would create.",
        )
        parser.add_argument(
            "--attribution-only",
            action="store_true",
            help=(
                "Mark the passthrough prompts' charges as already aggregated, so that they name who made the calls "
                "without adding them to the totals and budgets. By default they are counted, as they never were."
            ),
        )

    def write_result(self, result: BackfillResult) -> None:
        """
        Write what the backfill found.

        :param result: The backfill's result.
        """
        llmclient_plans = result.planned_of_kind(already_aggregated=True)
        passthrough_plans = result.planned_of_kind(already_aggregated=False)
        self.stdout.write(f"Prompt entries read: {result.entries}")
        self.stdout.write(
            f"LLMClient prompts to attribute: {len(llmclient_plans)} ({tokens_of(llmclient_plans)} tokens, "
            "already in the totals)"
        )
        self.stdout.write(
            f"Passthrough prompts to charge: {len(passthrough_plans)} ({tokens_of(passthrough_plans)} tokens, "
            "never charged)"
        )
        for reason, count in result.skipped.most_common():
            self.stdout.write(f"Skipped, {reason}: {count}")

    def handle(self, *args, **options):
        """Plan the charges, and create them with --apply."""
        self.handle_begin()
        since = parse_since(options["since"])
        result = plan_backfill(since)
        self.write_result(result)
        if not options["apply"]:
            charges = 0
            for plan in result.planned:
                charges += len(plan.resource_locators)
            self.stdout.write(
                self.style.WARNING(f"Dry run: would create {charges} charges. Pass --apply to create them.")
            )
            self.handle_completed_success()
            return
        count_in_totals = not options["attribution_only"]
        created = apply_backfill(result, count_in_totals=count_in_totals)
        self.stdout.write(self.style.SUCCESS(f"Created {created} charges."))
        self.handle_completed_success()


__all__ = ["Command", "parse_since"]
