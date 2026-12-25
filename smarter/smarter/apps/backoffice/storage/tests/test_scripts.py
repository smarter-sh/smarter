"""Test the numbered SQL scripts of an app's database."""

from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.storage import scripts
from smarter.apps.backoffice.storage.exceptions import AppStorageRefusedError
from smarter.apps.backoffice.storage.models import DatabaseScript
from smarter.apps.backoffice.storage.tasks import storage

from .base_classes import TestStorageBase

CREATE = """
-- the patients' visits
CREATE TABLE visits (id INT PRIMARY KEY AUTO_INCREMENT, note TEXT);
CREATE TRIGGER visits_trim BEFORE INSERT ON visits FOR EACH ROW
BEGIN
    SET NEW.note = TRIM(NEW.note);
    SET NEW.note = UPPER(NEW.note);
END;
INSERT INTO visits (note) VALUES ('  100% well  ');
"""
"""A script whose trigger has semicolons in its body, and whose data has a percent sign."""


class TestScripts(TestStorageBase):
    """Propose, approve and run scripts, as App Builder, a person and a worker do."""

    def approve(self, script: DatabaseScript) -> DatabaseScript:
        """Approve a script as the person who read it."""
        return scripts.approve(script.pk, self.non_admin_user, script.sql)

    def test_an_approved_script_runs_once_after_a_backup(self):
        database = self.ready_database()
        first = scripts.propose(database, "Create visits!", CREATE)
        self.assertEqual((first.number, first.file_name), (1, "001-create-visits.sql"))
        self.assertEqual(storage.run_database_scripts(database.pk), 0)
        self.approve(first)
        self.assertEqual(self.queued("run_database_scripts"), [(database.pk,)])
        self.assertEqual(storage.run_database_scripts(database.pk), 1)
        first.refresh_from_db()
        self.assertEqual((first.status, first.error, first.approved_by), ("done", "", self.non_admin_user))
        self.assertEqual(self.as_owner(database, "SELECT note FROM visits"), (("100% WELL",),))
        # there was nothing to back up before the first script.
        self.assertEqual(first.backup, "")
        second = self.approve(scripts.propose(database, "empty visits", "DELETE FROM visits"))
        storage.run_database_scripts(database.pk)
        second.refresh_from_db()
        self.assertIn(second.backup, self.objects)
        self.assertEqual(storage.run_database_scripts(database.pk), 0)

    def test_scripts_run_in_order(self):
        """An approved script waits for the one before it."""
        database = self.ready_database()
        first = scripts.propose(database, "one", "CREATE TABLE one (id INT)")
        self.approve(scripts.propose(database, "two", "CREATE TABLE two (id INT)"))
        self.assertEqual(storage.run_database_scripts(database.pk), 0)
        self.approve(first)
        self.assertEqual(storage.run_database_scripts(database.pk), 2)

    def test_a_script_that_fails_is_rewritten(self):
        database = self.ready_database()
        script = self.approve(scripts.propose(database, "one", "CREATE TABLE one (id INT); INSERT INTO two VALUES (1)"))
        self.assertEqual(storage.run_database_scripts(database.pk), 0)
        script.refresh_from_db()
        self.assertEqual(script.status, "failed")
        self.assertIn("two", script.error)
        again = scripts.propose(database, "one", "INSERT INTO one VALUES (1)", number=1)
        self.assertEqual((again.pk, again.status, again.error), (script.pk, "proposed", ""))
        self.approve(again)
        self.assertEqual(storage.run_database_scripts(database.pk), 1)

    def test_a_script_reaches_only_its_own_database(self):
        database = self.ready_database()
        script = self.approve(scripts.propose(database, "spy", "SELECT * FROM mysql.user"))
        storage.run_database_scripts(database.pk)
        script.refresh_from_db()
        self.assertEqual(script.status, "failed")

    def test_only_what_was_read_is_approved(self):
        database = self.ready_database()
        script = scripts.propose(database, "one", "CREATE TABLE one (id INT)")
        with self.assertRaisesRegex(AppStorageRefusedError, "changed since"):
            scripts.approve(script.pk, self.non_admin_user, "CREATE TABLE two (id INT)")
        self.approve(script)
        with self.assertRaisesRegex(AppStorageRefusedError, "isn't waiting"):
            self.approve(script)
        with self.assertRaisesRegex(AppStorageRefusedError, "can't be changed"):
            scripts.propose(database, "one", "DROP TABLE one", number=1)

    def test_what_is_refused(self):
        database = self.new_database()
        for name, sql, number in (
            ("a", " ", None),
            ("a", "x" * (scripts.MAX_SQL + 1), None),
            ("!", "x", None),
            ("a", "x", 5),
        ):
            with self.subTest(name=name, number=number), self.assertRaises(AppStorageRefusedError):
                scripts.propose(database, name, sql, number)

    def test_a_backup_that_fails_stops_the_script(self):
        database = self.ready_database()
        self.as_owner(database, "CREATE TABLE one (id INT)")
        script = self.approve(scripts.propose(database, "drop", "DROP TABLE one"))
        self.provider.storage.fail = "the bucket is gone"
        storage.run_database_scripts(database.pk)
        script.refresh_from_db()
        self.assertEqual(script.status, "failed")
        self.assertIn("did not run", script.error)
        self.assertEqual(self.as_owner(database, "SHOW TABLES"), (("one",),))

    def test_a_lost_script_fails(self):
        database = self.new_database()
        script = scripts.propose(database, "one", "x")
        long_ago = timezone.now() - scripts.LOST_AFTER * 2
        DatabaseScript.objects.filter(pk=script.pk).update(status="running", updated_at=long_ago)
        with patch.object(storage.lifecycle, "measure_databases", return_value=0):
            storage.measure_storage()
        script.refresh_from_db()
        self.assertEqual((script.status, script.error), ("failed", scripts.LOST))
