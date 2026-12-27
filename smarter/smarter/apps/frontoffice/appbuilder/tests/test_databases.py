"""Test App Builder's tools for an app's own database, on the MariaDB server of the Docker stack."""

from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.storage.models import DatabaseScript
from smarter.apps.backoffice.storage.tasks.storage import run_database_scripts
from smarter.apps.backoffice.storage.tests.base_classes import TestStorageBase
from smarter.apps.frontoffice.appbuilder.assistant import databases, tools
from smarter.apps.frontoffice.appbuilder.assistant.base import invalid
from smarter.apps.frontoffice.appbuilder.assistant.context import ProjectContext
from smarter.apps.frontoffice.appbuilder.assistant.toolkit import AppBuilderToolkit
from smarter.apps.frontoffice.appbuilder.const import GUIDANCE_PATH, PERMISSIONS_PATH
from smarter.apps.frontoffice.appbuilder.models import AppFile
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.lib import json

from .base_classes import TestAppProjectBase

SQL = "CREATE TABLE visits (id INT PRIMARY KEY);"


class TestDatabaseTools(TestAppProjectBase, TestStorageBase):
    """
    Test that App Builder runs scripts in the database of its app.

    ``setUp`` creates a real database on the MariaDB server of the Docker stack, and a project with the manifest that
    declares it. There is no Celery worker: when a tool waits for one, :meth:`work` runs the scripts in the test's own
    process instead of sleeping.

    The tests prove these rules:

    - The user approves each script, except one that Smarter will refuse because its database doesn't exist. Such a
      script doesn't run later either, even if the database is created in the meantime.
    - A script that ran is saved in the app's repository, and can't be changed. One that failed can be replaced.
    - A tool that waits too long reports that the script has not finished, and doesn't fail.
    - The project's permission rules, and a connected folder that can't be written, prevent the script from running.
    """

    def setUp(self):
        super().setUp()
        self.database = self.ready_database("clinic")
        self.project = self.new_project()
        rules = {
            "permissions": {"allow": ["Edit(./**)"], "deny": ["Edit(src/backoffice/databases/scripts/secret*/**)"]}
        }
        self.save_file(GUIDANCE_PATH, "Read the ADRs first.")
        self.save_file(PERMISSIONS_PATH, json.dumps(rules))
        self.save_file("src/backoffice/databases/clinic.yaml", "kind: Database", "Database", self.database.name)
        self.toolkit = AppBuilderToolkit(ProjectContext.from_project(self.project, 1))
        # no worker takes the queued task, so the first look at the script runs it, and nothing waits.
        self.enterContext(patch.object(databases.time, "sleep", side_effect=self.work))
        self.works = True

    def save_file(self, path: str, content: str, kind: str = "", name: str = "") -> None:
        """Save one of the project's files: a manifest that App Builder wrote, or a file of the template."""
        AppFile.objects.create(
            project=self.project,
            path=path,
            content=content,
            kind=kind,
            name=name,
            generated_digest="" if kind else content_digest(content),
            written_at=timezone.now(),
        )

    def work(self, seconds: float) -> None:
        """Do what the worker does, instead of waiting."""
        if self.works:
            run_database_scripts(self.database.pk)

    def run_script(self, sql: str = SQL, **arguments):
        """Call the tool, as the harness does once the person allowed it."""
        call = {"purpose": "Makes a table.", "database": self.database.name, "name": "create visits", "sql": sql}
        return self.toolkit.call(tools.RUN_DATABASE_SCRIPT, call | arguments)

    def test_the_person_allows_each_script(self):
        self.assertEqual(self.toolkit.waits_for(tools.RUN_DATABASE_SCRIPT), ToolWait.USER)
        self.assertEqual(self.toolkit.waits_for(tools.DATABASE_STATUS), ToolWait.NONE)

    def test_a_script_for_a_database_that_does_not_exist(self):
        """The person isn't asked, and the script never runs without them, even if the database appears meanwhile."""
        call = {"purpose": "Makes a table.", "database": self.database.name, "name": "create visits", "sql": SQL}
        self.assertEqual(self.toolkit.waits_for(tools.RUN_DATABASE_SCRIPT, call), ToolWait.USER)
        with patch.object(self.toolkit.databases, "find", return_value=(None, "database: it doesn't exist yet.")):
            self.assertEqual(self.toolkit.waits_for(tools.RUN_DATABASE_SCRIPT, call), ToolWait.NONE)
            self.assertIn("go on with the manifests", self.run_script().message)
        self.assertEqual(self.toolkit.waits_for(tools.RUN_DATABASE_SCRIPT, call), ToolWait.NONE)
        self.assertIn("only just created", self.run_script().message)
        self.assertFalse(DatabaseScript.objects.filter(database=self.database).exists())

    def test_a_script_runs_and_is_kept_in_the_repository(self):
        result = self.run_script()
        path = f"src/backoffice/databases/scripts/{self.database.name}/001-create-visits.sql"
        self.assertEqual((result.status, result.message), ("ran", f"{path} ran."))
        self.assertEqual(self.as_owner(self.database, "SHOW TABLES"), (("visits",),))
        self.assertEqual(self.toolkit.context.files[path].content, SQL)
        self.assertEqual(self.app_builder_tasks["save_app_file"].delay.call_args.args[1:3], (path, SQL))
        script = DatabaseScript.objects.get(database=self.database)
        self.assertEqual(script.approved_by, self.non_admin_user)
        status = self.toolkit.call(tools.DATABASE_STATUS, {"database": self.database.name})
        assert status.matches is not None
        state = status.matches[0]
        assert isinstance(state, dict)
        self.assertEqual((state["status"], state["connection"]), ("ready", self.database.name))
        self.assertEqual(state["scripts"], [{"script": "001-create-visits.sql", "status": "done", "error": ""}])

    def test_a_script_that_fails_is_corrected(self):
        result = self.run_script("INSERT INTO visits VALUES (1)")
        self.assertEqual(result.status, "failed")
        self.assertIn("with number 1", result.message)
        self.assertEqual(self.run_script(number=1).status, "ran")
        self.assertIn("can't be changed", self.run_script(number=1).message)

    def test_a_slow_script(self):
        self.works = False
        with patch.object(databases, "WAIT_SECONDS", 0):
            result = self.run_script()
        self.assertEqual(result.status, "saved")
        self.assertIn("hasn't finished", result.message)

    def test_what_is_refused(self):
        self.assertIn(self.database.name, self.run_script(database="other").message)
        with patch.object(self.toolkit.context, "refusal", return_value="path: denied"):
            self.assertEqual(self.run_script().message, "path: denied")
        with patch.object(self.toolkit.files, "put", return_value=invalid("path: the folder is gone")):
            self.assertEqual(self.run_script().message, "path: the folder is gone")
        type(self.database).objects.filter(pk=self.database.pk).update(status="failed", status_reason="No room.")
        self.assertIn("isn't ready: it is failed. No room.", self.run_script().message)
        self.assertFalse(DatabaseScript.objects.filter(database=self.database).exists())
        self.database.delete()
        status = self.toolkit.call(tools.DATABASE_STATUS, {"database": self.database.name})
        self.assertIn("doesn't exist yet", status.message)
