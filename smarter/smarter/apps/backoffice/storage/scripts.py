"""
The numbered SQL scripts that make an app's database what it is (ADR-054).

App Builder writes a script, the person reads and approves it, and a worker runs it, once, in the order of the numbers,
as the person's own login. The database is backed up first. A script that has run is never changed: a later change to
the database is a new script.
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
"""The longest script, in characters."""

LOST_AFTER = datetime.timedelta(hours=2)
"""How long after a script started it counts as lost, e.g. because its worker was replaced while it ran."""

LOST = "Smarter was interrupted while the script ran. Look at the database's tables to see how far it came."
"""What a lost script's error says."""

REPLACEABLE = (DatabaseScript.StatusChoices.PROPOSED, DatabaseScript.StatusChoices.FAILED)
"""The statuses in which a script may still be rewritten."""


def script_name(name: str) -> str:
    """
    Return a script's name in snake case.

    :param name: What the script does, e.g. ``Create appointments``.
    :returns: The name, e.g. ``create_appointments``.
    :raises AppStorageRefusedError: If it has no letter or digit.
    """
    words = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not words:
        raise AppStorageRefusedError("Name the script for what it does, e.g. create_appointments.")
    return words[:100]


def propose(database: Database, name: str, sql: str, number: Optional[int] = None) -> DatabaseScript:
    """
    Save a script for the person to read and approve.

    :param database: The Database.
    :param name: What the script does, in a few words.
    :param sql: Its statements.
    :param number: Its number, to rewrite one that hasn't run or that failed, or None for the next.
    :returns: The script.
    :raises AppStorageRefusedError: If it is empty or too long, or its number is that of a script that ran.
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
    Approve a script, so that a worker runs it.

    :param script_id: The script's id.
    :param user: Who approves it: the Database's owner, which the caller has checked.
    :param sql: The statements that the person read. A script that was rewritten since isn't approved.
    :returns: The script.
    :raises AppStorageRefusedError: If it isn't waiting for approval, or it was rewritten.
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
    Mark the next script as running, if it is approved and every one before it is done.

    :param database_id: The Database's id.
    :returns: The script, or None if there is nothing to run.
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
    Back the database up, run a script, and record how it went.

    :param script: The script, which :func:`start_next` marked as running.
    :returns: True if every statement succeeded.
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
    # the backup's storage fails in many ways, and none of them may leave the script running forever.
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
    Run a Database's approved scripts, in order, until one fails or waits for approval.

    :param database_id: The Database's id.
    :returns: How many succeeded.
    """
    count = 0
    while True:
        script = start_next(database_id)
        if script is None or not run(script):
            return count
        count += 1


def fail_lost_scripts() -> int:
    """
    Mark the scripts whose worker disappeared while they ran as failed.

    :returns: How many there were.
    """
    started_before = timezone.now() - LOST_AFTER
    lost = DatabaseScript.objects.filter(status=DatabaseScript.StatusChoices.RUNNING, updated_at__lt=started_before)
    return lost.update(status=DatabaseScript.StatusChoices.FAILED, error=LOST, finished_at=timezone.now())


__all__ = ["approve", "fail_lost_scripts", "propose", "run_approved"]
