"""
The ``merge_duplicate_users`` command: merges the users that share an email address into one user.

Smarter requires that a user's email address is unique. Platforms that are older than this rule may have several users
with the same address. The migration ``account.0011_merge_duplicate_users`` merges them once on every platform, before
``account.0012_unique_user_email`` makes the address unique.

An operator uses this command before the upgrade, with ``--dry-run``, to see what the migration will merge, rename and
delete. Without ``--dry-run`` it performs the merge, which is only necessary on a database to which migration 0012 has
not been applied.

**Command line**

::

    python manage.py merge_duplicate_users [--dry-run] [--verbose]

- ``--dry-run``: report the changes without making them.
- ``--verbose``: also list every row that is moved or deleted.

:mod:`smarter.apps.core.account.migrations.utils.user_merge` contains the rules of the merge. The user who signed in
most recently is kept.
"""

from smarter.apps.core.account.migrations.utils.user_merge import (
    historical_apps,
    merge_duplicate_users,
)
from smarter.lib.django.management.base import SmarterCommand


class Command(SmarterCommand):
    """
    Implements ``manage.py merge_duplicate_users``, which merges or reports duplicate users.

    The command prints one line for each email address that more than one user has, followed by each row that is
    renamed. Running it again after a merge changes nothing, because no duplicates remain.

    It uses the historical models that migrations use
    (:func:`~smarter.apps.core.account.migrations.utils.user_merge.historical_apps`), so a dry run also works on a
    database that a newer version of Smarter has not migrated yet.
    """

    help = "Merge the users that share an email address into the one who signed in most recently."

    def add_arguments(self, parser):
        """
        Define the command's options.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be merged, renamed and deleted, without changing anything.",
        )
        parser.add_argument(
            "--verbose",
            action="store_true",
            help="Also list every row that is moved or deleted.",
        )

    def handle(self, *args, **options):
        """
        Merge the duplicate users, or report what a merge would do.

        :param args: Unused.
        :param options: The parsed command-line options.
        """
        self.handle_begin()
        dry_run: bool = options.get("dry_run", False)
        verbose: bool = options.get("verbose", False)

        apps = historical_apps()
        reports = merge_duplicate_users(apps, dry_run=dry_run)
        for report in reports:
            self.stdout.write(report.summary())
            for line in report.renamed:
                self.stdout.write(self.style.WARNING(f"  renamed {line}"))
            if not verbose:
                continue
            for line in report.moved:
                self.stdout.write(f"  moved {line}")
            for line in report.deleted:
                self.stdout.write(f"  deleted {line}")

        if dry_run:
            verb = "would be merged"
        else:
            verb = "were merged"
        self.stdout.write(self.style.SUCCESS(f"{len(reports)} email addresses had more than one user, and {verb}."))
        self.handle_completed_success()
