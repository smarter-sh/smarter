"""
URL configuration for the storage app's web console API endpoints, at ``/api/web/storage/``.

``databases/`` and ``file-stores/`` each provide a list endpoint, and clone, rename and delete actions. ``databases/``
also provides endpoints that return the owner's login credentials, list and approve SQL scripts, and email a backup
(:mod:`smarter.apps.backoffice.storage.views.databases`).

These endpoints are part of Smarter's Django-React integration: the console authenticates with the browser's Django
session and CSRF token. See :doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path, re_path

from smarter.apps.backoffice.storage.const import namespace
from smarter.apps.backoffice.storage.views.databases import (
    DatabaseBackupApiView,
    DatabaseLoginApiView,
    DatabaseScriptApproveApiView,
    DatabaseScriptsApiView,
)
from smarter.apps.backoffice.storage.views.listview.api import (
    DatabaseListApiCloneView,
    DatabaseListApiDeleteView,
    DatabaseListApiRenameView,
    DatabaseListApiView,
    FileStoreListApiCloneView,
    FileStoreListApiDeleteView,
    FileStoreListApiRenameView,
    FileStoreListApiView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case

app_name = namespace


class StorageApiWebReverseNames:
    """Reverse URL names for the storage app's web console API endpoints."""

    namespace = f"{path_namespace}:{namespace}"

    database_listview = to_snake_case(DatabaseListApiView.__name__)
    database_listview_all = to_snake_case(DatabaseListApiView.__name__) + "_all"
    database_clone = to_snake_case(DatabaseListApiCloneView.__name__)
    database_delete = to_snake_case(DatabaseListApiDeleteView.__name__)
    database_rename = to_snake_case(DatabaseListApiRenameView.__name__)
    database_login = to_snake_case(DatabaseLoginApiView.__name__)
    database_backup = to_snake_case(DatabaseBackupApiView.__name__)
    database_scripts = to_snake_case(DatabaseScriptsApiView.__name__)
    database_script_approve = to_snake_case(DatabaseScriptApproveApiView.__name__)

    file_store_listview = to_snake_case(FileStoreListApiView.__name__)
    file_store_listview_all = to_snake_case(FileStoreListApiView.__name__) + "_all"
    file_store_clone = to_snake_case(FileStoreListApiCloneView.__name__)
    file_store_delete = to_snake_case(FileStoreListApiDeleteView.__name__)
    file_store_rename = to_snake_case(FileStoreListApiRenameView.__name__)


urlpatterns = [
    path("databases/listview/", DatabaseListApiView.as_view(), name=StorageApiWebReverseNames.database_listview_all),
    re_path(
        r"^databases/listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        DatabaseListApiView.as_view(),
        name=StorageApiWebReverseNames.database_listview,
    ),
    path(
        "databases/clone/<int:database_id>/<str:new_name>/",
        DatabaseListApiCloneView.as_view(),
        name=StorageApiWebReverseNames.database_clone,
    ),
    path(
        "databases/delete/<int:database_id>/",
        DatabaseListApiDeleteView.as_view(),
        name=StorageApiWebReverseNames.database_delete,
    ),
    path(
        "databases/rename/<int:database_id>/<str:new_name>/",
        DatabaseListApiRenameView.as_view(),
        name=StorageApiWebReverseNames.database_rename,
    ),
    path(
        "databases/login/<int:database_id>/",
        DatabaseLoginApiView.as_view(),
        name=StorageApiWebReverseNames.database_login,
    ),
    path(
        "databases/backup/<int:database_id>/",
        DatabaseBackupApiView.as_view(),
        name=StorageApiWebReverseNames.database_backup,
    ),
    path(
        "databases/scripts/<int:database_id>/",
        DatabaseScriptsApiView.as_view(),
        name=StorageApiWebReverseNames.database_scripts,
    ),
    path(
        "databases/scripts/<int:database_id>/approve/<int:number>/",
        DatabaseScriptApproveApiView.as_view(),
        name=StorageApiWebReverseNames.database_script_approve,
    ),
    path(
        "file-stores/listview/", FileStoreListApiView.as_view(), name=StorageApiWebReverseNames.file_store_listview_all
    ),
    re_path(
        r"^file-stores/listview/(?:(?P<ownership_filter>owned|shared|all)/)?$",
        FileStoreListApiView.as_view(),
        name=StorageApiWebReverseNames.file_store_listview,
    ),
    path(
        "file-stores/clone/<int:file_store_id>/<str:new_name>/",
        FileStoreListApiCloneView.as_view(),
        name=StorageApiWebReverseNames.file_store_clone,
    ),
    path(
        "file-stores/delete/<int:file_store_id>/",
        FileStoreListApiDeleteView.as_view(),
        name=StorageApiWebReverseNames.file_store_delete,
    ),
    path(
        "file-stores/rename/<int:file_store_id>/<str:new_name>/",
        FileStoreListApiRenameView.as_view(),
        name=StorageApiWebReverseNames.file_store_rename,
    ),
]
