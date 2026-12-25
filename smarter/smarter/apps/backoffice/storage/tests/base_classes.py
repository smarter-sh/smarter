"""Base classes of the storage app's tests: no task reaches a worker, no file AWS, and no email a person."""

import secrets
from typing import Any
from unittest.mock import MagicMock

from smarter.apps.backoffice.storage import databases, server
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.storage.provide import provide
from smarter.apps.backoffice.storage.tasks import queue
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.core.infrastructure.services import configure_email
from smarter.apps.core.infrastructure.services.email import InMemoryEmailService
from smarter.common.conf import smarter_settings
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher


def install_app_storage() -> None:
    """Set the stack's MariaDB up for app databases, as ``manage.py initialize_app_storage`` does.

    It may run again.
    """
    password = smarter_settings.subsystem_sql_root_password
    assert password is not None
    server.install(smarter_settings.subsystem_sql_root_username, password.get_secret_value())


class TestStorageQueuedTasksMixin(SmarterTestBase):
    """
    Keep every storage task from reaching a worker, for a whole test class (ADR-030, rule 10).

    :attr:`storage_tasks` holds a stand-in for each task, by its function's name, which :meth:`setUp` resets. List it
    last among a test class's bases.
    """

    storage_tasks: dict[str, MagicMock]
    _storage_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._storage_tasks_patcher = QueuedTasksPatcher(queue)
        cls.storage_tasks = cls._storage_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._storage_tasks_patcher.stop()

    def setUp(self):
        super().setUp()
        self._storage_tasks_patcher.forget()

    def queued(self, name: str) -> list[tuple[Any, ...]]:
        """Return the arguments of each time a task was queued, in order."""
        return [call.args for call in self.storage_tasks[name].delay.call_args_list]


class TestStorageBase(TestAccountMixin, TestStorageQueuedTasksMixin):
    """Databases on the stack's own MariaDB, with the private bucket and email in memory."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        install_app_storage()

    def setUp(self):
        super().setUp()
        self.provider = InMemoryProvider()
        self.email = InMemoryEmailService()
        configure_provider(lambda: self.provider)
        configure_email(lambda: self.email)
        self.addCleanup(configure_provider, None)
        self.addCleanup(configure_email, None)
        self.objects = self.provider.storage.objects

    def unsaved(self, model, name: str, **fields):
        """Return a new resource of the non-admin user's, which is kept forever unless ``fields`` says otherwise."""
        fields.setdefault("lifecycle", model.LifecycleChoices.FOREVER)
        unique_name = f"{name}_{secrets.token_hex(4)}"
        return model(name=unique_name, user_profile=self.non_admin_user_profile, description="A test.", **fields)

    def delete_database(self, database: Database) -> None:
        """Delete a test's Database, and its database on the server."""
        name = Database.objects.filter(pk=database.pk).values_list("database_name", flat=True).first()
        Database.objects.filter(pk=database.pk).delete()
        server.drop_database(name or databases.database_name_of(database))

    def new_database(self, name: str = "test_clinic", **fields) -> Database:
        """Save a Database, whose database doesn't exist yet."""
        database = self.unsaved(Database, name, **fields)
        database.save()
        self.addCleanup(self.delete_database, database)
        return database

    def ready_database(self, name: str = "test_clinic", **fields) -> Database:
        """Save a Database, and create its database."""
        database = self.new_database(name, **fields)
        ready = databases.provision(database.pk)
        assert ready is not None
        return ready

    def new_file_store(self, name: str = "test_documents", **fields) -> FileStore:
        """Save a FileStore, with its folder."""
        file_store = self.unsaved(FileStore, name, **fields)
        file_store.save()
        self.addCleanup(FileStore.objects.filter(pk=file_store.pk).delete)
        provide(file_store)
        return file_store

    def as_owner(self, database: Database, statement: str):
        """Run a statement as the person whose app it is."""
        password = databases.owner_password_of(database)
        name = str(database.database_name)
        with server.connect(database.owner_username, password, name) as connection, connection.cursor() as cursor:
            cursor.execute(statement)
            return cursor.fetchall()
