"""Test SAMDatabaseBroker and SAMFileStoreBroker."""

import datetime
import os

from django.utils import timezone

from smarter.apps.backoffice.llmtool.models import PluginDataSql
from smarter.apps.backoffice.storage import databases, server
from smarter.apps.backoffice.storage.manifest.brokers.database import SAMDatabaseBroker
from smarter.apps.backoffice.storage.manifest.brokers.file_store import (
    SAMFileStoreBroker,
)
from smarter.apps.backoffice.storage.manifest.brokers.stored_data import (
    SAMStoredDataBroker,
)
from smarter.apps.backoffice.storage.manifest.models.common import SAMStorageLifecycle
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.storage.tests.base_classes import (
    TestStorageQueuedTasksMixin,
    install_app_storage,
)
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest

NAME = "test_clinic"
UNUSED = "deleteAfterDaysUnused: 180"


class StorageBrokerTests(TestSAMBrokerBaseClass, TestStorageQueuedTasksMixin):
    """The tests that both kinds share."""

    broker_class: type[SAMStoredDataBroker]
    model: type[Database] | type[FileStore]
    manifest_file: str

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath(self.manifest_file)
        self.addCleanup(self.model.objects.filter(user_profile=self.user_profile).delete)

    @property
    def SAMBrokerClass(self):
        return self.broker_class

    def text(self) -> str:
        """Return the test manifest's text."""
        with open(self.get_data_full_filepath(self.manifest_file), encoding="utf-8") as f:
            return f.read()

    def apply(self, **replacements: tuple[str, str]):
        """Apply the test manifest, with some of its lines replaced, and return the row."""
        text = self.text()
        for old, new in replacements.values():
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.broker_class(request=self.request, manifest=parse_manifest(text)).apply(self.request, **self.kwargs)
        return self.model.objects.get(user_profile=self.user_profile, name=NAME)

    def describe(self):
        """Return the described manifest."""
        broker = self.broker_class(request=self.request, manifest=parse_manifest(self.text()))
        response = broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        return json.loads(response.content)["data"]

    def test_example_manifest(self):
        response = self.broker.example_manifest(self.request)
        manifest = self.broker_class._pydantic_model(**json.loads(response.content)["data"])
        lifecycle = manifest.model_dump()["spec"]["config"]["lifecycle"]
        self.assertEqual(lifecycle["deleteAfterDaysUnused"], 180)

    def test_apply_and_describe(self):
        row = self.apply()
        self.assertEqual((row.limit_mb, row.lifecycle, row.unused_days), (500, "unused", 180))
        data = self.describe()
        self.assertEqual(data["spec"]["config"]["limitMb"], 500)
        self.assertEqual(data["spec"]["config"]["lifecycle"]["deleteAfterDaysUnused"], 180)
        self.assertEqual(data["status"]["limitBytes"], 500 * 1024 * 1024)
        self.assertEqual(self.queued("measure_storage"), [()])

    def test_apply_unchanged_does_not_save(self):
        updated_at = self.apply().updated_at
        self.assertEqual(self.apply().updated_at, updated_at)

    def test_a_new_lifecycle_starts_its_notices_again(self):
        row = self.apply()
        self.model.objects.filter(pk=row.pk).update(notice_days=7, notified_on=timezone.now().date())
        self.assertEqual(self.apply().notice_days, 7)
        row = self.apply(lifecycle=(UNUSED, "keepForever: true"))
        self.assertEqual((row.lifecycle, row.unused_days, row.notice_days), ("forever", None, None))
        self.assertIsNone(self.describe()["status"]["deletesOn"])

    def test_dates(self):
        today = timezone.now().date()
        with self.assertRaisesRegex(SAMBrokerError, "has passed"):
            self.apply(lifecycle=(UNUSED, f"deleteOn: {today}"))
        later = today + datetime.timedelta(days=90)
        row = self.apply(lifecycle=(UNUSED, f"deleteOn: {later}"))
        self.assertEqual(row.deletes_on, None if row.status == "deleted" else later)
        # once the date has passed, the same manifest can still be applied and described.
        self.model.objects.filter(pk=row.pk).update(delete_on=today)
        self.apply(lifecycle=(UNUSED, f"deleteOn: {today}"))
        self.describe()

    def test_a_limit_that_the_platform_does_not_allow(self):
        with self.assertRaisesRegex(SAMBrokerError, "at most"):
            self.apply(limit=("limitMb: 500", "limitMb: 9999999"))

    def test_the_lifecycle_is_a_choice_of_one(self):
        for fields in ({}, {"keepForever": False}, {"keepForever": True, "deleteAfterDaysUnused": 90}):
            with self.subTest(fields=fields), self.assertRaisesRegex(SAMValidationError, "exactly one"):
                SAMStorageLifecycle.model_validate(fields)
        with self.assertRaises(Exception):
            self.apply(lifecycle=(UNUSED, "deleteAfterDaysUnused: 5"))

    def test_get(self):
        self.apply()
        response = self.broker.get(self.request, name=NAME)
        items = json.loads(response.content)["data"]["data"]["items"]
        self.assertEqual([item["name"] for item in items], [NAME])

    def test_delete(self):
        self.apply()
        self.broker.delete(self.request, **self.kwargs)
        self.assertFalse(self.model.objects.filter(user_profile=self.user_profile, name=NAME).exists())
        broker = self.broker_class(request=self.request, manifest=parse_manifest(self.text()))
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.delete(self.request, **self.kwargs)
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request, **self.kwargs)

    def test_not_implemented(self):
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.prompt):
            with self.subTest(method=method.__name__), self.assertRaises(SAMBrokerNotImplementedError):
                method(self.request, **self.kwargs)
        response = self.broker.logs(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))


class TestSmarterDatabaseBroker(StorageBrokerTests):
    """Test the Database's broker."""

    broker_class = SAMDatabaseBroker
    model = Database
    manifest_file = "database.yaml"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        install_app_storage()

    def test_a_worker_creates_the_database(self):
        row = self.apply()
        self.assertEqual(row.status, "pending")
        self.assertEqual(self.queued("provision_database"), [(row.pk,)])
        server.create_database(databases.database_name_of(row))
        self.addCleanup(server.drop_database, databases.database_name_of(row))
        databases.provision(row.pk)
        self._storage_tasks_patcher.forget()
        row = self.apply()
        self.assertEqual(self.queued("provision_database"), [])
        status = self.describe()["status"]
        self.assertEqual(
            (status["state"], status["connection"], status["ownerPasswordSecret"]),
            ("ready", NAME, f"{NAME}_owner_password"),
        )
        self.assertNotIn(databases.owner_password_of(row), json.dumps(status))
        kinds = [kind for kind, rows in SAMDatabaseBroker.references(row) if list(rows)]
        self.assertEqual(kinds, ["SqlConnection", "Secret"])
        self.assertFalse(SAMDatabaseBroker.has_dependents(row))
        self.assertFalse(PluginDataSql.objects.filter(connection_id=row.connection_id).exists())

    def test_a_failed_database_is_tried_again(self):
        row = self.apply()
        Database.objects.filter(pk=row.pk).update(status="failed", status_reason="no route")
        row = self.apply()
        self.assertEqual((row.status, row.status_reason), ("pending", ""))


class TestSmarterFileStoreBroker(StorageBrokerTests):
    """Test the FileStore's broker."""

    broker_class = SAMFileStoreBroker
    model = FileStore
    manifest_file = "file_store.yaml"

    def test_it_is_ready_at_once(self):
        row = self.apply()
        self.assertEqual((row.status, row.folder), ("ready", f"app-storage/files/{row.pk}"))
        self.assertEqual(SAMFileStoreBroker.references(row), [])


# unittest collects every TestCase that a module holds. The shared tests run only in the two classes above.
del StorageBrokerTests
