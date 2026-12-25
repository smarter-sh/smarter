"""Test that a worker creates, backs up and deletes an app's database, on the stack's own MariaDB."""

import gzip
import os
from unittest.mock import patch

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.storage import backups, databases, server
from smarter.apps.backoffice.storage.exceptions import (
    AppStorageError,
    AppStorageRefusedError,
)
from smarter.apps.backoffice.storage.models import Database
from smarter.apps.backoffice.storage.tasks import storage
from smarter.apps.core.secret.models import Secret

from .base_classes import TestStorageBase


class TestDatabases(TestStorageBase):
    """Follow a database from its creation to its deletion."""

    def test_provision_makes_the_database_its_secrets_and_its_connection(self):
        database = self.new_database()
        self.assertTrue(storage.provision_database(database.pk))
        database.refresh_from_db()
        self.assertTrue(database.is_ready)
        self.assertEqual(database.database_name, databases.database_name_of(database))
        connection = database.connection
        assert connection is not None
        self.assertEqual(connection.name, database.name)
        self.assertEqual(connection.user_profile, self.non_admin_user_profile)
        # the app's own login works through the SqlConnection that SqlPlugins use.
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY, note TEXT)")
        self.as_owner(database, "INSERT INTO visits VALUES (1, 'first')")
        self.assertIn("first", str(connection.execute_query("SELECT note FROM visits", limit=5)))
        names = set(Secret.objects.filter(user_profile=self.non_admin_user_profile).values_list("name", flat=True))
        self.assertLessEqual({f"{database.name}_owner_password", f"{database.name}_app_password"}, names)

    def test_provision_again_changes_nothing(self):
        database = self.ready_database()
        password = databases.owner_password_of(database)
        with patch.object(databases.server, "create_database") as create:
            databases.provision(database.pk)
        create.assert_not_called()
        database.refresh_from_db()
        self.assertEqual(databases.owner_password_of(database), password)

    def test_a_deleted_secret_is_made_again(self):
        database = self.ready_database()
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        assert database.owner_password is not None
        Secret.objects.filter(pk=database.owner_password.pk).delete()
        database.refresh_from_db()
        with self.assertRaises(AppStorageRefusedError):
            databases.owner_password_of(database)
        databases.provision(database.pk)
        database.refresh_from_db()
        self.assertEqual(self.as_owner(database, "SHOW TABLES"), (("visits",),))

    def test_a_name_that_is_taken(self):
        """A Secret of the person's own is never overwritten."""
        database = self.new_database()
        secret = Secret(
            user_profile=self.non_admin_user_profile,
            name=f"{database.name}_app_password",
            description="Mine.",
            encrypted_value=Secret.encrypt("mine"),
        )
        secret.save()
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.assertFalse(storage.provision_database(database.pk))
        database.refresh_from_db()
        self.assertEqual(database.status, Database.StatusChoices.FAILED)
        self.assertIn(secret.name, database.status_reason)
        secret.refresh_from_db()
        self.assertEqual(secret.get_secret(), "mine")

    def test_a_server_that_refuses_is_tried_again(self):
        database = self.new_database()
        with patch.object(databases.server, "create_database", side_effect=AppStorageError("no route")):
            with self.assertRaises(AppStorageError):
                storage.provision_database.run(database.pk)
        database.refresh_from_db()
        self.assertEqual(database.status_reason, "no route")
        self.assertTrue(storage.provision_database(database.pk))
        database.refresh_from_db()
        self.assertTrue(database.is_ready)
        self.assertEqual(database.status_reason, "")

    def test_a_database_that_is_gone(self):
        self.assertFalse(storage.provision_database(-1))
        self.assertEqual(storage.backup_database(-1), "")
        self.assertFalse(storage.email_database_backup(-1))
        databases.record_failure(-1, AppStorageError("x"))

    def test_deleting_it_deletes_everything_after_a_final_backup(self):
        database = self.ready_database()
        name = str(database.database_name)
        connection_id = database.connection_id
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY, note TEXT)")
        self.as_owner(database, "INSERT INTO visits VALUES (1, 'kept for a month')")
        self.as_owner(
            database, "CREATE TRIGGER trim BEFORE INSERT ON visits FOR EACH ROW SET NEW.note = TRIM(NEW.note)"
        )
        # a full database is backed up too, with its triggers.
        server.close_database(name)
        database.delete()
        self.assertFalse(SqlConnection.objects.filter(pk=connection_id).exists())
        self.assertFalse(Secret.objects.filter(name__startswith=database.name).exists())
        self.assertEqual(self.queued("remove_database"), [(name,)])
        key = storage.remove_database(name)
        self.assertTrue(key.startswith(f"app-storage/deleted/{name}/"), key)
        dump = gzip.decompress(self.objects[key].content).decode()
        self.assertIn("kept for a month", dump)
        self.assertIn("TRIGGER", dump)
        self.assertNotIn(name, server.database_sizes())
        # the task may run again.
        self.assertEqual(storage.remove_database(name), "")

    def test_a_database_is_kept_when_its_backup_fails(self):
        database = self.ready_database()
        name = str(database.database_name)
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        self.provider.storage.fail = "the bucket is gone"
        with self.assertRaises(Exception):
            databases.remove(name)
        self.assertIn(name, server.database_sizes())

    def test_an_empty_database_needs_no_backup(self):
        database = self.ready_database()
        self.assertEqual(databases.remove(str(database.database_name)), "")
        self.assertEqual(self.objects, {})

    def test_a_backup_that_cannot_be_made(self):
        database = self.ready_database()
        name = str(database.database_name)
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        with patch.object(backups.server, "table_names", return_value=["visits"]):
            with self.assertRaisesRegex(AppStorageError, "the backup failed"):
                backups.back_up(name, database.owner_username, "wrong password")
        with patch.object(backups, "LAST_LINE", b"never"):
            with self.assertRaisesRegex(AppStorageError, "cut short"):
                backups.back_up(name, database.owner_username, databases.owner_password_of(database))

    def test_the_nightly_backup(self):
        database = self.ready_database()
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        storage.backup_databases()
        self.assertIn((database.pk,), self.queued("backup_database"))
        key = storage.backup_database(database.pk)
        self.assertIn(key, self.objects)
        self.provider.ready = False
        self.assertEqual(storage.backup_databases(), 0)

    def test_a_backup_by_email(self):
        """The link goes to the owner alone: the platform's admin gets no copy."""
        database = self.ready_database()
        self.assertFalse(storage.email_database_backup(database.pk))
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        self.assertTrue(storage.email_database_backup(database.pk))
        email = self.email.outbox[-1]
        self.assertEqual(email.recipients, [self.non_admin_user.email])
        self.assertEqual(email.bcc, [])
        self.assertIn(database.name, email.subject)

    def test_the_name_on_the_server_says_whose_it_is(self):
        database = self.new_database()
        account_number = str(self.account.account_number).replace("-", "")
        user_id = self.non_admin_user.pk
        name = databases.database_name_of(database)
        self.assertTrue(name.startswith(f"app_{account_number}_{user_id}_"), name)
        self.assertTrue(name.endswith(f"_{database.pk}"), name)
        self.assertNotIn(self.non_admin_user.username, name)

    def test_the_names_of_two_databases_never_clash(self):
        """A long name is cut short, and a name of symbols alone leaves no words.

        The id still tells them apart.
        """
        database = self.new_database()
        other = self.new_database()
        for own_name in ("clinic", "a-very-long-name-" * 10, "---"):
            database.name = own_name
            other.name = own_name
            name = databases.database_name_of(database)
            # what the stored procedure check_app_name() accepts.
            self.assertRegex(name, r"^app_[a-z0-9_]{1,50}$")
            self.assertNotIn("__", name)
            self.assertNotEqual(name, databases.database_name_of(other))

    def test_the_option_file_escapes_the_password(self):
        text = backups.option_file_text("me", 'a"b\\c')
        self.assertIn('password="a\\"b\\\\c"', text)

    def test_the_password_goes_through_a_pipe(self):
        """The command can read the whole text, to its end, and the pipe is closed afterwards."""
        text = backups.option_file_text("me", "a password")
        with backups.option_pipe(text) as options:
            self.assertEqual(os.read(options, 65536).decode("utf-8"), text)
            self.assertEqual(os.read(options, 65536), b"")
        with self.assertRaises(OSError):
            os.fstat(options)

    def test_a_backup_writes_no_password_to_the_disk(self):
        database = self.ready_database()
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        password = databases.owner_password_of(database)
        with patch.object(backups.Path, "write_text") as write_text:
            with patch.object(backups.subprocess, "Popen", wraps=backups.subprocess.Popen) as popen:
                key = backups.back_up(str(database.database_name), database.owner_username, password)
        self.assertIn(key, self.objects)
        write_text.assert_not_called()
        command = popen.call_args.args[0]
        self.assertTrue(command[1].startswith("--defaults-file=/dev/fd/"))
        self.assertNotIn(password, " ".join(command))
