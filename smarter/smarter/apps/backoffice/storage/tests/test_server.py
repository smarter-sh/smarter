"""Test the server of the apps' databases, against the stack's own MariaDB."""

import secrets
from unittest.mock import patch

import pymysql

from smarter.apps.backoffice.storage import server
from smarter.apps.backoffice.storage.const import PROCEDURES_DATABASE, STORAGE_ACCOUNT
from smarter.apps.backoffice.storage.exceptions import AppStorageError
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.models import Secret
from smarter.common.conf import smarter_settings


class TestServer(TestAccountMixin):
    """Create, fill, close and delete real databases, as Smarter, a person and an app do."""

    app: str
    other_app: str
    logins: server.AppDatabaseLogins
    other_logins: server.AppDatabaseLogins
    smarter_admin: UserProfile

    @classmethod
    def setUpClass(cls):
        """Set the server up, and create two apps' databases whose names differ only where a wildcard would match."""
        super().setUpClass()
        cls.smarter_admin = smarter_cached_objects.smarter_admin_user_profile
        password = smarter_settings.subsystem_sql_root_password
        assert password is not None
        server.install(smarter_settings.subsystem_sql_root_username, password.get_secret_value())
        suffix = secrets.token_hex(4)
        cls.app = f"app_t_{suffix}"
        cls.other_app = f"app_tx{suffix}"
        cls.logins = server.create_database(cls.app)
        cls.other_logins = server.create_database(cls.other_app)
        cls.run_as_owner(cls.app, "CREATE TABLE visits (id INT PRIMARY KEY, note TEXT)")

    @classmethod
    def tearDownClass(cls):
        """Delete the databases."""
        for name in (cls.app, cls.other_app):
            server.drop_database(name)
        super().tearDownClass()

    @classmethod
    def run_as_owner(cls, database: str, statement: str):
        """Run a statement as the person whose app it is."""
        with server.connect(cls.logins.owner_username, cls.logins.owner_password, database) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement)
                return cursor.fetchall()

    def run_as_app(self, statement: str):
        """Run a statement as the app."""
        with server.connect(self.logins.app_username, self.logins.app_password, self.app) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement)
                return cursor.fetchall()

    def run_as_storage(self, statement: str):
        """Run a statement as the account that Smarter calls the procedures as."""
        password = server.storage_password()
        with server.connect(STORAGE_ACCOUNT, password, PROCEDURES_DATABASE) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement)
                return cursor.fetchall()

    def test_app_changes_rows_and_nothing_else(self):
        self.run_as_app("INSERT INTO visits VALUES (1, 'héllo 🌍')")
        self.addCleanup(self.run_as_app, "DELETE FROM visits WHERE id = 1")
        self.assertEqual(self.run_as_app("SELECT note FROM visits WHERE id = 1"), (("héllo 🌍",),))
        for statement in ("DROP TABLE visits", "CREATE TABLE more (id INT)", "ALTER TABLE visits ADD x INT"):
            with self.assertRaises(AppStorageError):
                self.run_as_app(statement)

    def test_owner_reaches_only_their_own_database(self):
        for database in (self.other_app, smarter_settings.subsystem_sql_database, "mysql", PROCEDURES_DATABASE):
            with self.assertRaises(AppStorageError):
                self.run_as_owner(database, "SELECT 1")

    def test_storage_account_only_calls_its_procedures(self):
        """It may not run the helper that runs any statement, read a table, or see an app's data."""
        for statement in (
            "CALL run_statement('SELECT 1')",
            "SELECT * FROM mysql.user",
            "CREATE USER intruder",
            f"SHOW TABLES FROM `{self.app}`",
        ):
            with self.assertRaises(AppStorageError):
                self.run_as_storage(statement)

    def test_names_that_are_not_an_apps_are_refused(self):
        names = (smarter_settings.subsystem_sql_database, "mysql", "app_", "app_A", "app_a`b", "app_a'; --", "app_a.b")
        for name in names:
            for function in (server.create_database, server.drop_database, server.close_database):
                with self.assertRaises(AppStorageError):
                    function(name)

    def test_a_closed_database_can_be_read_and_emptied(self):
        self.run_as_app("INSERT INTO visits VALUES (2, 'kept')")
        server.close_database(self.app)
        self.addCleanup(server.open_database, self.app)
        with self.assertRaises(AppStorageError):
            self.run_as_app("INSERT INTO visits VALUES (3, 'refused')")
        with self.assertRaises(AppStorageError):
            self.run_as_owner(self.app, "CREATE TABLE more (id INT)")
        self.assertEqual(self.run_as_app("SELECT id FROM visits"), ((2,),))
        self.run_as_app("DELETE FROM visits")
        server.open_database(self.app)
        self.run_as_app("INSERT INTO visits VALUES (3, 'taken')")
        self.run_as_app("DELETE FROM visits")

    def test_sizes(self):
        sizes = server.database_sizes()
        self.assertGreater(sizes[self.app], 0)
        self.assertEqual(sizes[self.other_app], 0)
        self.assertNotIn(smarter_settings.subsystem_sql_database, sizes)

    def test_creating_again_changes_the_passwords_and_keeps_the_data(self):
        old = self.other_logins
        new = server.create_database(self.other_app)
        with self.assertRaises(AppStorageError):
            with server.connect(old.owner_username, old.owner_password):
                pass
        with server.connect(new.owner_username, new.owner_password, self.other_app):
            pass

    def test_drop_is_repeatable(self):
        name = f"app_gone_{secrets.token_hex(4)}"
        server.create_database(name)
        server.drop_database(name)
        server.drop_database(name)
        self.assertNotIn(name, server.database_sizes())

    def test_no_password_is_shown(self):
        shown = repr(self.logins)
        self.assertNotIn(self.logins.owner_password, shown)
        self.assertNotIn(self.logins.app_password, shown)

    def test_storage_password_is_a_secret_that_only_its_owner_reads(self):
        """No other account may name it in a connection, although it belongs to the Smarter admin."""
        secret = Secret.objects.get(name=STORAGE_ACCOUNT, user_profile=self.smarter_admin)
        self.assertEqual(secret.get_secret(), server.storage_password())
        readable = Secret.objects.filter(pk=secret.pk).with_read_permission_for(self.non_admin_user)
        self.assertFalse(readable.exists())

    def test_a_server_that_is_not_set_up(self):
        with patch.object(server, "STORAGE_ACCOUNT", "no_such_secret"):
            with self.assertRaisesRegex(AppStorageError, "initialize_app_storage"):
                server.storage_password()

    def test_a_server_that_cannot_be_reached(self):
        with patch.object(server.pymysql, "connect", side_effect=pymysql.OperationalError(2003, "no route")):
            with self.assertRaisesRegex(AppStorageError, "no route"):
                server.drop_database(self.app)
        self.assertEqual(server.error_text(pymysql.MySQLError()), "MySQLError")
