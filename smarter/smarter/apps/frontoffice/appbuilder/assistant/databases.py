"""
The tools with which App Builder's LLM works on an app's own database (ADR-054): run an SQL script, and see how it went.

The LLM never has a login. It writes a numbered script, which is kept in the app's repository. The person reads the whole
of it, because Smarter shows them the call and waits for their permission. Then a worker backs the database up and runs
the script (:mod:`smarter.apps.backoffice.storage.scripts`).
"""

import time
from collections.abc import Sequence
from typing import Optional, Union

from smarter.apps.backoffice.storage import scripts
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.backoffice.storage.models import Database, DatabaseScript
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.appbuilder.signals import (
    app_database_script_approved,
)
from smarter.lib.typing import SmarterDictType

from .base import AppToolResult, invalid
from .context import ProjectContext
from .files import FileTools
from .tools import DatabaseStatusArguments, RunDatabaseScriptArguments

SCRIPTS_FOLDER = "src/backoffice/databases/scripts"
"""The folder of the app's repository that has a folder of SQL scripts for each Database."""

WAIT_SECONDS = 30
"""How long a call waits for the worker before it tells the LLM to look again later."""

POLL_SECONDS = 1
"""How often it looks."""

UNFINISHED = (DatabaseScript.StatusChoices.APPROVED, DatabaseScript.StatusChoices.RUNNING)
"""The statuses of a script that a worker has yet to finish."""


def script_path(database_name: str, file_name: str) -> str:
    """
    Return where the app's repository has a script.

    :param database_name: The Database's name.
    :param file_name: The script's, e.g. ``001-create-visits.sql``.
    :returns: Its path, e.g. ``src/backoffice/databases/scripts/clinic/001-create-visits.sql``.
    """
    return f"{SCRIPTS_FOLDER}/{database_name}/{file_name}"


def script_summary(script: DatabaseScript) -> SmarterDictType:
    """
    Return what the LLM reads about a script, whose text is in the project.

    :param script: The script.
    :returns: Its file's name, its status, and why it failed.
    """
    return {"script": script.file_name, "status": str(script.status), "error": script.error}


class DatabaseTools:
    """
    The tools of one prompt that work on its app's databases.

    :param context: The project, as the prompt reads and changes it.
    :param files: The tools that write the project's files.
    """

    def __init__(self, context: ProjectContext, files: FileTools):
        self.context = context
        self.files = files
        self.refused: set[str] = set()
        """The databases that didn't exist when a script was meant for them, whose scripts nobody was asked to allow."""

    def find(self, name: str) -> tuple[Optional[Database], str]:
        """
        Return one of the app's databases.

        :param name: The Database's name.
        :returns: The Database and an empty message, or None and what the LLM is told.
        """
        manifests = self.context.manifests.values()
        names = [file.name for file in manifests if file.kind == SAMKinds.DATABASE.value]
        if name not in names:
            return None, f"database: this app's Databases are: {', '.join(names) or 'none yet'}."
        database = Database.objects.filter(user_profile=self.context.user_profile, name=name).first()
        if database is None:
            return None, f"database: {name} doesn't exist yet. Apply its manifest first."
        return database, ""

    def must_ask(self, name: str) -> bool:
        """
        Return whether to ask the person to allow a script, which is pointless for a database that doesn't exist.

        :param name: The Database's name.
        :returns: False if :meth:`run_script` will refuse the script. It then does so even if the database is created
            before the call runs, because nobody allowed it.
        """
        if name in self.refused:
            return False
        database, _ = self.find(name)
        if database is None:
            self.refused.add(name)
            return False
        return True

    def run_script(self, request: RunDatabaseScriptArguments) -> AppToolResult:
        """
        Save a script in the project, and have a worker run it.

        The person has read it, and allowed the call.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM: whether the script ran, and why it failed.
        """
        database, message = self.find(request.database)
        if database is None:
            return invalid(f"{message} Until then, keep the SQL in docs/Design.md, and go on with the manifests.")
        if request.database in self.refused:
            return invalid(
                f"database: {request.database} was only just created. Offer the script again in your next turn."
            )
        refusal = self.context.refusal("Edit", script_path(database.name, "001-any.sql"))
        if refusal:
            return invalid(refusal)
        if not self.is_ready(database):
            return invalid(f"database: {database.name} isn't ready: it is {database.status}. {database.status_reason}")
        try:
            script = scripts.propose(database, request.name, request.sql, request.number)
            path = script_path(database.name, script.file_name)
            saved = self.files.put(path, request.sql)
            if saved.status != "saved":
                if request.number is None:
                    # a script that never runs would keep those after it from running.
                    script.delete()
                return saved
            scripts.approve(script.pk, self.context.user_profile.user, request.sql)
        except AppStorageRefusedError as e:
            return invalid(str(e))
        project_id = self.context.project_id
        app_database_script_approved.send(sender=self.__class__, project_id=project_id, script_id=script.pk)
        return self.outcome(script, path)

    def is_ready(self, database: Database) -> bool:
        """
        Return whether a database can be used, once the worker that creates it had a while to finish.

        :param database: The Database.
        :returns: True if it can.
        """
        self.wait_while(database, (Database.StatusChoices.PENDING,))
        return database.is_ready

    @staticmethod
    def wait_while(row: Union[Database, DatabaseScript], statuses: Sequence[str]) -> None:
        """
        Read a row again until a worker has changed its status, for :data:`WAIT_SECONDS` at most.

        :param row: The row.
        :param statuses: The statuses that a worker has yet to change.
        """
        deadline = time.monotonic() + WAIT_SECONDS
        row.refresh_from_db()
        while row.status in statuses and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
            row.refresh_from_db()

    def outcome(self, script: DatabaseScript, path: str) -> AppToolResult:
        """
        Wait for a script to finish, for a while.

        :param script: The script.
        :param path: Its path in the project.
        :returns: What the tool tells the LLM.
        """
        self.wait_while(script, UNFINISHED)
        if script.status == DatabaseScript.StatusChoices.DONE:
            return AppToolResult(status="ran", message=f"{path} ran.")
        if script.status == DatabaseScript.StatusChoices.FAILED:
            message = f"{path} failed: {script.error}. Correct it, and call this again with number {script.number}."
            return AppToolResult(status="failed", message=message)
        return AppToolResult(status="saved", message=f"{path} is approved, but hasn't finished. Look again in a while.")

    def status(self, request: DatabaseStatusArguments) -> AppToolResult:
        """
        Return the state of one of the app's databases.

        :param request: The tool's arguments.
        :returns: What the tool tells the LLM. It has no login, password or address in it.
        """
        database, message = self.find(request.database)
        if database is None:
            return invalid(message)
        rows = DatabaseScript.objects.filter(database=database)
        state: SmarterDictType = {
            "status": str(database.status),
            "reason": database.status_reason,
            "connection": database.connection.name if database.connection else None,
            "percentUsed": database.percent_used,
            "isFull": database.is_full,
            "deletesOn": database.deletes_on.isoformat() if database.deletes_on else None,
            "scripts": [script_summary(script) for script in rows],
        }
        return AppToolResult(status="found", matches=[state])


__all__ = ["SCRIPTS_FOLDER", "WAIT_SECONDS", "DatabaseTools", "script_path"]
