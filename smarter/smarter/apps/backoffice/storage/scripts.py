"""
Manage the numbered SQL scripts that define and change the structure of an app's database (ADR-054).

A script passes through three steps. App Builder proposes it (:func:`propose`), the Database's owner reviews and
approves it (:func:`approve`), and a Celery worker runs it (:func:`run_approved`). Scripts run strictly in numerical
order, with the owner's database login, and each is preceded by a backup of the database.

Once a script has run successfully it is immutable, and any further change to the database requires a new script. A
script that failed can be rewritten, and must then be approved again.
"""

import datetime
import re
from typing import Optional

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from smarter.apps.core.account.models import User
from smarter.lib import logging

from . import server
from .backups import back_up
from .databases import owner_password_of
from .exceptions import AppStorageError, AppStorageRefusedError
from .models import Database, DatabaseScript

logger = logging.getSmarterLogger(__name__)

MAX_SQL = 1_000_000
"""The maximum length of a script, in characters."""

LOST_AFTER = datetime.timedelta(hours=2)
"""The time after which a script that is still running is considered to be lost.

A script is lost if its worker terminates while the script is running, e.g. because the worker's pod was replaced.
"""

LOST = "Smarter was interrupted while the script ran. Look at the database's tables to see how far it came."
"""The error message that is recorded for a lost script."""

REPLACEABLE = (DatabaseScript.StatusChoices.PROPOSED, DatabaseScript.StatusChoices.FAILED)
"""The statuses in which a script can still be rewritten."""


def script_name(name: str) -> str:
    """
    Normalize the name of a script to snake case.

    :param name: A short description of what the script does, e.g. ``Create appointments``.
    :returns: The normalized name, e.g. ``create_appointments``, truncated to 100 characters.
    :raises AppStorageRefusedError: If the name contains no ASCII letters or digits.
    """
    words = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not words:
        raise AppStorageRefusedError("Name the script for what it does, e.g. create_appointments.")
    return words[:100]


def propose(database: Database, name: str, sql: str, number: Optional[int] = None) -> DatabaseScript:
    """
    Save a script, which then awaits the approval of the Database's owner.

    :param database: The Database.
    :param name: A short description of what the script does.
    :param sql: The SQL statements.
    :param number: The number of an existing script to replace, which must not have been approved unless it failed, or
        None to add a new script.
    :returns: The saved script.
    :raises AppStorageRefusedError: If the script is empty or too long, its name is invalid, its number is out of
        sequence, or the existing script with that number can no longer be changed.
    """
    if not sql.strip():
        raise AppStorageRefusedError("The script is empty.")
    if len(sql) > MAX_SQL:
        raise AppStorageRefusedError(f"The script is longer than {MAX_SQL} characters. Split it into several.")
    words = script_name(name)
    with transaction.atomic():
        Database.objects.select_for_update().get(pk=database.pk)
        scripts = DatabaseScript.objects.filter(database=database)
        last = scripts.aggregate(last=Max("number"))["last"] or 0
        next_number = int(last) + 1
        if number is None:
            number = next_number
        if number < 1 or number > next_number:
            raise AppStorageRefusedError(f"The next script's number is {next_number}, not {number}.")
        script = scripts.filter(number=number).first()
        if script is None:
            script = DatabaseScript(database=database, number=number)
        elif script.status not in REPLACEABLE:
            raise AppStorageRefusedError(
                f"Script {number} has been approved, so it can't be changed. Write a new one, number {next_number}."
            )
        script.name = words
        script.sql = sql
        script.status = DatabaseScript.StatusChoices.PROPOSED
        script.approved_by = None
        script.approved_at = None
        script.finished_at = None
        script.error = ""
        script.save()
    return script


def approve(script_id: int, user: User, sql: str) -> DatabaseScript:
    """
    Approve a script, and queue its execution.

    :param script_id: The primary key of the script.
    :param user: The user who approves the script. The caller must verify that this is the Database's owner.
    :param sql: The SQL that the user reviewed. It must match the current SQL of the script, so that a script that was
        rewritten after the review is not approved.
    :returns: The approved script.
    :raises AppStorageRefusedError: If the script is not awaiting approval, or has changed since the user reviewed it.
    """
    # pylint: disable=import-outside-toplevel
    from .tasks.queue import queue_run_database_scripts

    with transaction.atomic():
        script = DatabaseScript.objects.select_for_update().get(pk=script_id)
        if script.status != DatabaseScript.StatusChoices.PROPOSED:
            raise AppStorageRefusedError(f"Script {script.number} isn't waiting for approval: it is {script.status}.")
        if script.sql != sql:
            raise AppStorageRefusedError(f"Script {script.number} has changed since you read it. Read it again.")
        script.status = DatabaseScript.StatusChoices.APPROVED
        script.approved_by = user
        script.approved_at = timezone.now()
        script.save()
        queue_run_database_scripts(script.database_id)
    logger.info("user %s approved script %s of Database %s", user.pk, script.number, script.database_id)
    return script


def start_next(database_id: int) -> Optional[DatabaseScript]:
    """
    Mark the next script of a Database as running, if it is approved and all of the preceding scripts have succeeded.

    :param database_id: The primary key of the Database.
    :returns: The script to run, or None if there is none, or the Database does not exist or is not ready.
    """
    with transaction.atomic():
        database = Database.objects.select_for_update().filter(pk=database_id).first()
        if database is None or not database.is_ready:
            return None
        waiting = DatabaseScript.objects.filter(database=database).exclude(status=DatabaseScript.StatusChoices.DONE)
        script = waiting.order_by("number").first()
        if script is None or script.status != DatabaseScript.StatusChoices.APPROVED:
            return None
        script.status = DatabaseScript.StatusChoices.RUNNING
        script.save()
    return script


def run(script: DatabaseScript) -> bool:
    """
    Back up the database, run a script, and record the outcome.

    Failures are recorded in the script's ``status`` and ``error``, and are not raised.

    :param script: The script, which :func:`start_next` has marked as running.
    :returns: True if the script succeeded.
    """
    database = script.database
    name = str(database.database_name)
    try:
        password = owner_password_of(database)
        script.backup = back_up(name, database.owner_username, password)
        server.run_script(database.owner_username, password, name, script.sql)
        script.status = DatabaseScript.StatusChoices.DONE
        script.error = ""
    except AppStorageError as e:
        script.status = DatabaseScript.StatusChoices.FAILED
        script.error = e.message
    # object storage can raise a variety of exceptions, none of which may leave the script marked as running.
    # pylint: disable=broad-except
    except Exception as e:
        logger.error("script %s of Database %s failed: %s", script.number, database.pk, type(e).__name__, exc_info=True)
        script.status = DatabaseScript.StatusChoices.FAILED
        script.error = "Smarter could not back up the database first, so the script did not run."
    script.finished_at = timezone.now()
    script.save()
    logger.info("script %s of Database %s is %s", script.number, database.pk, script.status)
    return script.status == DatabaseScript.StatusChoices.DONE


def run_approved(database_id: int) -> int:
    """
    Run the approved scripts of a Database in order, stopping at the first that fails or is not approved.

    :param database_id: The primary key of the Database.
    :returns: The number of scripts that succeeded.
    """
    count = 0
    while True:
        script = start_next(database_id)
        if script is None or not run(script):
            return count
        count += 1


def fail_lost_scripts() -> int:
    """
    Mark lost scripts as failed.

    A script is lost if it is still running after :data:`LOST_AFTER`, because its worker terminated.

    :returns: The number of scripts that were marked as failed.
    """
    started_before = timezone.now() - LOST_AFTER
    lost = DatabaseScript.objects.filter(status=DatabaseScript.StatusChoices.RUNNING, updated_at__lt=started_before)
    return lost.update(status=DatabaseScript.StatusChoices.FAILED, error=LOST, finished_at=timezone.now())


__all__ = ["approve", "fail_lost_scripts", "propose", "run_approved"]
