"""
The ``delete_orphan_dns_records`` command, which deletes the DNS records of LLMClients that no longer exist.

Celery Beat runs the same task daily. The command is for an operator who wants to see its effect first, with
``--dry-run``, or does not want to wait for it.
"""

from smarter.apps.frontoffice.llmclient.tasks.delete_orphan_dns_records import (
    MAX_DELETIONS_PER_RUN,
    delete_orphan_dns_records,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Delete the orphaned A records of LLMClients, or list them with ``--dry-run``.

    It runs :func:`~smarter.apps.frontoffice.llmclient.tasks.delete_orphan_dns_records.delete_orphan_dns_records`
    synchronously. The task's module lists the safeguards that apply.
    """

    help = (
        "Delete the A records, in the zone of the environment's API domain, of hosts that no LLMClient or LLMHost "
        f"uses, at most {MAX_DELETIONS_PER_RUN} per run. Runs only in the AWS environments. Celery Beat runs this "
        "daily. Use --dry-run to list the orphaned records without deleting them."
    )

    def add_arguments(self, parser):
        """
        Add the ``--dry-run`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--dry-run", action="store_true", help="List the orphaned records, but delete nothing.")

    def handle(self, *args, **options):
        """
        Delete the records, or list them, and print each name and the total.

        :param args: Positional arguments, which are ignored.
        :param options: The parsed options, of which ``dry_run`` is used.
        """
        self.handle_begin()
        dry_run = options["dry_run"]
        names = delete_orphan_dns_records(dry_run=dry_run)
        verb = "Would delete" if dry_run else "Deleted"
        for name in names:
            self.stdout.write(f"{verb} the orphaned A record {name}")
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(names)} orphaned A records."))
        self.handle_completed_success()
