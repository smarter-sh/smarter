"""Test how full storage is watched, and when its data is deleted."""

import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.storage import lifecycle, server
from smarter.apps.backoffice.storage.exceptions import AppStorageError
from smarter.apps.backoffice.storage.models import Database, StoredData
from smarter.apps.backoffice.storage.receivers import handle_sql_plugin_responded
from smarter.apps.backoffice.storage.tasks import storage

from .base_classes import TestStorageBase

UNUSED = StoredData.LifecycleChoices.UNUSED
DATE = StoredData.LifecycleChoices.DATE
MB = 1024 * 1024


class TestLifecycle(TestStorageBase):
    """Measure, warn, close, give notice and delete."""

    def today(self, days: int = 0) -> datetime.date:
        """Return the date some days from now."""
        return timezone.now().date() + datetime.timedelta(days=days)

    def subjects(self) -> list[str]:
        """Return the subjects of the emails sent so far."""
        return [email.subject for email in self.email.outbox]

    def test_a_database_fills_up_and_empties(self):
        database = self.ready_database(limit_mb=1)
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        name = str(database.database_name)
        for size, subjects, is_full in (
            (MB // 2, 0, False),
            (MB * 85 // 100, 1, False),
            (MB * 90 // 100, 1, False),
            (MB, 2, True),
            (MB + 1, 2, True),
            (MB // 2, 2, False),
            (MB * 85 // 100, 3, False),
        ):
            with self.subTest(size=size), patch.object(lifecycle.server, "database_sizes", return_value={name: size}):
                lifecycle.measure_databases()
                database.refresh_from_db()
                self.assertEqual((len(self.email.outbox), database.is_full), (subjects, is_full))
                self.assertEqual(database.size_bytes, size)
                if is_full:
                    with self.assertRaises(AppStorageError):
                        self.as_owner(database, "INSERT INTO visits VALUES (1)")
        self.as_owner(database, "INSERT INTO visits VALUES (1)")

    def test_one_that_the_server_lost(self):
        database = self.ready_database()
        with patch.object(lifecycle.server, "database_sizes", return_value={}):
            self.assertEqual(lifecycle.measure_databases(), 0)
        with (
            patch.object(lifecycle, "record_size", side_effect=AppStorageError("x")),
            patch.object(lifecycle.server, "database_sizes", return_value={database.database_name: 1}),
        ):
            self.assertEqual(lifecycle.measure_databases(), 0)

    def test_file_stores_are_measured(self):
        file_store = self.new_file_store(limit_mb=1)
        self.provider.storage.put_object(f"{file_store.folder}/a.pdf", b"x" * 100)
        self.provider.storage.put_object(f"{file_store.folder}0/not-mine.pdf", b"x" * 100)
        self.assertGreaterEqual(lifecycle.measure_file_stores(), 1)
        file_store.refresh_from_db()
        self.assertEqual(file_store.size_bytes, 100)
        self.provider.storage.fail = "gone"
        self.assertEqual(lifecycle.measure_file_stores(), 0)
        self.provider.ready = False
        self.assertEqual(lifecycle.measure_file_stores(), 0)

    def test_two_notices_then_deletion(self):
        """Data is deleted only a week after the second email, however late the emails were."""
        database = self.ready_database(lifecycle=DATE, delete_on=self.today(20))
        self.as_owner(database, "CREATE TABLE visits (id INT PRIMARY KEY)")
        pair = ("Database", database.pk)
        self.assertNotIn(pair, lifecycle.check_lifecycles())
        database.refresh_from_db()
        self.assertEqual((database.notice_days, len(self.email.outbox)), (30, 1))
        self.assertNotIn(pair, lifecycle.check_lifecycles())
        self.assertEqual(len(self.email.outbox), 1)
        # the platform was off for a month: the date passed, but the owner still gets the final week.
        Database.objects.filter(pk=database.pk).update(delete_on=self.today(-10))
        self.assertNotIn(pair, lifecycle.check_lifecycles())
        database.refresh_from_db()
        self.assertEqual((database.notice_days, database.deletes_on), (7, self.today(7)))
        self.assertEqual(len(self.email.outbox), 2)
        self.assertNotIn(pair, lifecycle.check_lifecycles())
        self.assertFalse(storage.delete_storage_data(*pair))
        Database.objects.filter(pk=database.pk).update(notified_on=self.today(-7))
        storage.check_storage_lifecycles()
        self.assertIn(pair, self.queued("delete_storage_data"))
        self.assertTrue(storage.delete_storage_data(*pair))
        database.refresh_from_db()
        self.assertEqual(database.status, StoredData.StatusChoices.DELETED)
        self.assertIn(database.final_backup, self.objects)
        self.assertIsNone(database.deletes_on)
        self.assertNotIn(database.database_name, server.database_sizes())
        self.assertEqual(len(self.email.outbox), 3)
        self.assertFalse(storage.delete_storage_data(*pair))
        # the final backup can still be had, for a month.
        self.assertTrue(storage.email_database_backup(database.pk))
        long_ago = timezone.now() - datetime.timedelta(days=31)
        Database.objects.filter(pk=database.pk).update(data_deleted_at=long_ago)
        self.assertGreaterEqual(lifecycle.forget_final_backups(), 1)

    def test_nothing_is_deleted_without_an_email(self):
        file_store = self.new_file_store(lifecycle=DATE, delete_on=self.today(-1))
        self.email.fail = "no mail today"
        for _ in range(2):
            self.assertNotIn(("FileStore", file_store.pk), lifecycle.check_lifecycles())
        file_store.refresh_from_db()
        self.assertIsNone(file_store.notice_days)

    def test_use_postpones_the_deletion(self):
        database = self.new_database(lifecycle=UNUSED, unused_days=60)
        long_ago = timezone.now() - datetime.timedelta(days=55)
        Database.objects.filter(pk=database.pk).update(
            status="ready", last_used_at=long_ago, notice_days=7, notified_on=self.today()
        )
        self.assertTrue(storage.record_storage_use("Database", database.pk))
        database.refresh_from_db()
        self.assertEqual((database.notice_days, database.deletes_on), (None, self.today(60)))
        self.assertFalse(storage.record_storage_use("Database", database.pk))

    def test_a_plugins_answer_is_use(self):
        database = self.ready_database()
        plugin = SimpleNamespace(plugin_data=SimpleNamespace(connection_id=database.connection_id))
        handle_sql_plugin_responded(None, plugin)
        self.assertEqual(self.queued("record_storage_use"), [])
        Database.objects.filter(pk=database.pk).update(last_used_at=None)
        handle_sql_plugin_responded(None, plugin)
        self.assertEqual(self.queued("record_storage_use"), [("Database", database.pk)])
        handle_sql_plugin_responded(None, SimpleNamespace(plugin_data=None))

    def test_a_file_stores_files_are_moved(self):
        file_store = self.new_file_store(lifecycle=DATE, delete_on=self.today(-1))
        self.provider.storage.put_object(f"{file_store.folder}/scans/a.pdf", b"a")
        lifecycle.update(file_store, notice_days=7, notified_on=self.today(-8))
        self.assertTrue(lifecycle.delete_data("FileStore", file_store.pk))
        self.assertEqual(list(self.objects), [f"app-storage/deleted/files/{file_store.pk}/scans/a.pdf"])
        folder = file_store.folder
        file_store.delete()
        self.assertEqual(self.queued("remove_files"), [(folder,)])
        self.assertEqual(storage.remove_files(folder), "")

    def test_an_owner_without_an_address_gets_no_email(self):
        file_store = self.new_file_store()
        with patch.object(file_store.user_profile.user, "email", ""):
            self.assertFalse(lifecycle.notices.send(file_store, lambda: lifecycle.notices.full(file_store)))
        self.assertFalse(lifecycle.notices.send(file_store, lambda: None))
        self.assertEqual(self.subjects(), [])
