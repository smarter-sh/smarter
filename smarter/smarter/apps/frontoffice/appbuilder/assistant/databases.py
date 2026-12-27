"""
Database changes: how App Builder creates tables and loads data in the app's own databases.

An app can store data of its own, such as a clinic's appointments. App Builder adds a Database, which is a kind of SAM resource, to
the app. Smarter creates the database empty, and App Builder writes SQL scripts that create the tables and load the data. An
incorrect SQL script can destroy the user's data, so Smarter has three safeguards (ADR-054):

- **The user approves every script.** The web console displays the entire script, and waits for the user to approve it.
- **Smarter backs up the database** before it runs each script.
- **Smarter keeps the database's password to itself.** App Builder's LLM writes the SQL, and a Celery worker connects to the database
  and runs the SQL.

**How it works**

For example, a clinic's app has a Database named ``clinic``, and needs a table of visits:

1. The LLM uses the ``smarter_app_run_database_script`` tool, with the name of the database and the SQL of the script.
2. :meth:`DatabaseTools.must_ask` checks that the database exists. If the database is missing, Smarter rejects the script
   immediately, and tells the LLM to apply the Database's manifest first.
3. The web console displays the script, and the user approves it.
4. :meth:`DatabaseTools.run_script` saves the script in the project's files, as
   ``src/backoffice/databases/scripts/clinic/001-create-visits.sql``.
5. A Celery worker backs up the database and runs the script, with the functions in
   :mod:`smarter.apps.backoffice.storage.scripts`.
6. :meth:`DatabaseTools.outcome` waits up to :data:`WAIT_SECONDS` seconds for the worker, and returns the outcome to the LLM. If the
   script fails, the outcome includes the database's error message, from which the LLM corrects the script. If the script takes
   longer, the LLM checks on the script later with the ``smarter_app_database_status`` tool.

Smarter numbers the scripts of each database, and runs them in the order of their numbers. The project's files therefore contain a
complete record of the scripts that App Builder ran.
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
"""The folder of the app's repository that contains a subfolder of SQL scripts for each Database."""

WAIT_SECONDS = 30
"""The maximum time, in seconds, that a tool call waits for a worker to finish.

After this time the call returns, and the LLM is told to check the status later.
"""

POLL_SECONDS = 1
"""The interval, in seconds, between status checks while waiting for a worker."""

UNFINISHED = (DatabaseScript.StatusChoices.APPROVED, DatabaseScript.StatusChoices.RUNNING)
"""The statuses of a script that has been approved but has not finished running."""


def script_path(database_name: str, file_name: str) -> str:
    """
    Return the path of a script in the app's repository.

    :param database_name: The Database's name.
    :param file_name: The script's file name, e.g. ``001-create-visits.sql``.
    :returns: The path, e.g. ``src/backoffice/databases/scripts/clinic/001-create-visits.sql``.
    """
    return f"{SCRIPTS_FOLDER}/{database_name}/{file_name}"


def script_summary(script: DatabaseScript) -> SmarterDictType:
    """
    Summarize a script for the LLM, without its SQL, which is available in the project's files.

    :param script: The script.
    :returns: The script's file name, status and error message.
    """
    return {"script": script.file_name, "status": str(script.status), "error": script.error}


class DatabaseTools:
    """
    The tools with which App Builder changes an app's databases, and checks their status.

    - ``smarter_app_run_database_script`` runs an SQL script, with :meth:`run_script`.
    - ``smarter_app_database_status`` reports whether a database is ready, how full the database is, and the outcome of each
      script, with :meth:`status`.

    App Builder can use the tools only with a Database that one of the app's own manifests declares.

    :param context: The state of the project.
    :param files: The file tools, which save the scripts to the project.
    """

    def __init__(self, context: ProjectContext, files: FileTools):
        self.context = context
        self.files = files
        self.refused: set[str] = set()
        """The names of the databases that did not exist when a script was first proposed for them.

        The user was not asked to approve those scripts, so they must not run in this prompt, even if the database is
        created before the call is processed.
        """

    def find(self, name: str) -> tuple[Optional[Database], str]:
        """
        Find one of the app's databases by name.

        :param name: The Database's name.
        :returns: The Database and an empty message, or None and an error message for the LLM.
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
        Return whether a script requires the user's approval.

        Approval is not requested for a database that does not exist, because the script could not run. The database's
        name is recorded, so that :meth:`run_script` rejects the unapproved script even if the database is created in
        the meantime.

        :param name: The Database's name.
        :returns: True if the user must approve the script, or False if :meth:`run_script` will reject it.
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
        Save an approved script to the project, and have a worker run it.

        The user has already reviewed the script and approved the call.

        :param request: The tool's arguments.
        :returns: The tool result, which states whether the script succeeded and, if it failed, why.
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
                    # scripts run in numerical order, so one that never runs would block all subsequent scripts.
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
        Return whether a database is ready, after allowing time for a worker to finish creating it.

        :param database: The Database.
        :returns: True if the database is ready for use.
        """
        self.wait_while(database, (Database.StatusChoices.PENDING,))
        return database.is_ready

    @staticmethod
    def wait_while(row: Union[Database, DatabaseScript], statuses: Sequence[str]) -> None:
        """
        Poll a row until its status changes, or until :data:`WAIT_SECONDS` have elapsed.

        :param row: The row, which is refreshed from the database.
        :param statuses: The statuses to wait on. Polling stops when the row has any other status.
        """
        deadline = time.monotonic() + WAIT_SECONDS
        row.refresh_from_db()
        while row.status in statuses and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
            row.refresh_from_db()

    def outcome(self, script: DatabaseScript, path: str) -> AppToolResult:
        """
        Wait for a script to finish, and report its outcome.

        :param script: The script.
        :param path: The script's path in the project.
        :returns: The tool result. If the script has not finished within :data:`WAIT_SECONDS`, the result says so.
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
        Report the status of one of the app's databases.

        :param request: The tool's arguments.
        :returns: The tool result, which contains no username, password or hostname.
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
