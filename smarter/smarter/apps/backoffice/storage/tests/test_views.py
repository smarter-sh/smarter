"""Test the console's Database and FileStore pages and their apis."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.backoffice.console.session.views import flags, sidebar
from smarter.apps.backoffice.storage import databases, scripts
from smarter.apps.backoffice.storage.api.web.urls import StorageApiWebReverseNames
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.storage.urls import StorageReverseNames
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json
from smarter.tests.resource_views import ResourceViewsTestMixin

from .base_classes import TestStorageBase, TestStorageQueuedTasksMixin

URL = "/api/web/storage/databases"


class DatabaseNames:
    """The Database pages' url names, as ResourceViewsTestMixin names them."""

    namespace = StorageReverseNames.namespace
    listview = StorageReverseNames.database_listview
    detailview = StorageReverseNames.database_detailview


class DatabaseWebNames:
    """The Database list api's url names, as ResourceViewsTestMixin names them."""

    namespace = StorageApiWebReverseNames.namespace
    listview = StorageApiWebReverseNames.database_listview
    listview_all = StorageApiWebReverseNames.database_listview_all
    clone = StorageApiWebReverseNames.database_clone
    delete = StorageApiWebReverseNames.database_delete
    rename = StorageApiWebReverseNames.database_rename


class FileStoreNames:
    """The FileStore pages' url names, as ResourceViewsTestMixin names them."""

    namespace = StorageReverseNames.namespace
    listview = StorageReverseNames.file_store_listview
    detailview = StorageReverseNames.file_store_detailview


class FileStoreWebNames:
    """The FileStore list api's url names, as ResourceViewsTestMixin names them."""

    namespace = StorageApiWebReverseNames.namespace
    listview = StorageApiWebReverseNames.file_store_listview
    listview_all = StorageApiWebReverseNames.file_store_listview_all
    clone = StorageApiWebReverseNames.file_store_clone
    delete = StorageApiWebReverseNames.file_store_delete
    rename = StorageApiWebReverseNames.file_store_rename


class TestDatabaseListViews(ResourceViewsTestMixin, TestAccountMixin, TestStorageQueuedTasksMixin):
    """Test the Database list and its actions."""

    model = Database
    reverse_names = DatabaseNames  # pyright: ignore[reportAssignmentType]
    web_reverse_names = DatabaseWebNames  # pyright: ignore[reportAssignmentType]
    id_kwarg = "database_id"
    resource_name_prefix = "test_database_views"

    @classmethod
    def create_resource(cls, name: str) -> Database:
        database = Database(name=name, user_profile=cls.user_profile, lifecycle="forever")
        database.save()
        return database

    def test_a_clone_is_a_new_empty_database(self):
        source = self.throwaway("source")
        Database.objects.filter(pk=source.pk).update(size_bytes=5, database_name=f"app_{source.pk}")
        data = self.post(self.web_id_url("clone", source.pk, new_name=f"{source.name}_copy"))
        self.assertEqual((data["sizeBytes"], data["databaseName"], data["status"]), (0, None, "pending"))
        self.assertEqual(self.queued("provision_database"), [(data["id"],)])

    def test_sidebar(self):
        console_flags = flags(self.non_admin_user)
        self.assertTrue(console_flags.storage)
        links = sidebar(self.non_admin_user, console_flags)
        self.assertEqual((links.databases, links.file_stores), ("/storage/", "/storage/file-stores/"))


class TestFileStoreListViews(ResourceViewsTestMixin, TestAccountMixin, TestStorageQueuedTasksMixin):
    """Test the FileStore list and its actions."""

    model = FileStore
    reverse_names = FileStoreNames  # pyright: ignore[reportAssignmentType]
    web_reverse_names = FileStoreWebNames  # pyright: ignore[reportAssignmentType]
    id_kwarg = "file_store_id"
    resource_name_prefix = "test_file_store_views"

    @classmethod
    def create_resource(cls, name: str) -> FileStore:
        file_store = FileStore(name=name, user_profile=cls.user_profile, lifecycle="forever")
        file_store.save()
        return file_store


class TestDatabaseViews(TestStorageBase):
    """Test what only a Database's owner may do."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.non_admin_user)

    def send(self, path: str, body=None, status: HTTPStatus = HTTPStatus.OK):
        """POST to one of the views, and return its JSON."""
        response = self.client.post(f"{URL}/{path}/", data=json.dumps(body or {}), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def test_the_owners_login(self):
        database = self.ready_database()
        with self.assertLogs(level="DEBUG") as logs:
            data = self.send(f"login/{database.pk}")
        password = databases.owner_password_of(database)
        self.assertEqual((data["username"], data["password"]), (database.owner_username, password))
        self.assertNotIn(password, "\n".join(logs.output))

    def test_nobody_else_gets_it(self):
        """Not even a superuser: the data is its owner's."""
        database = self.ready_database()
        self.client.force_login(self.admin_user)
        for path in (f"login/{database.pk}", f"backup/{database.pk}", f"scripts/{database.pk}"):
            self.send(path, status=HTTPStatus.NOT_FOUND)

    def test_before_it_is_ready(self):
        database = self.new_database()
        self.send(f"login/{database.pk}", status=HTTPStatus.CONFLICT)
        self.send(f"backup/{database.pk}", status=HTTPStatus.CONFLICT)

    def test_backup(self):
        database = self.ready_database()
        self.send(f"backup/{database.pk}")
        self.assertEqual(self.queued("email_database_backup"), [(database.pk,)])

    def test_scripts(self):
        database = self.new_database()
        sql = "CREATE TABLE one (id INT)"
        scripts.propose(database, "one", sql)
        rows = self.send(f"scripts/{database.pk}")["scripts"]
        self.assertEqual((rows[0]["fileName"], rows[0]["sql"]), ("001-one.sql", sql))
        approve = f"scripts/{database.pk}/approve"
        self.send(f"{approve}/1", status=HTTPStatus.BAD_REQUEST)
        self.send(f"{approve}/9", {"sql": sql}, status=HTTPStatus.NOT_FOUND)
        self.send(f"{approve}/1", {"sql": "something else"}, status=HTTPStatus.CONFLICT)
        self.assertEqual(self.send(f"{approve}/1", {"sql": sql})["status"], "approved")
        self.assertEqual(self.queued("run_database_scripts"), [(database.pk,)])
