"""
Django URL patterns for the storage app's web console pages.

- ``/storage/``, the Databases
- ``/storage/databases/<hashed_id>/``
- ``/storage/file-stores/``
- ``/storage/file-stores/<hashed_id>/``

The endpoints that the pages call are at ``/api/web/storage/`` (:mod:`smarter.apps.backoffice.storage.api.web.urls`).
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailview import DatabaseDetailView, FileStoreDetailView
from .views.listview.view import DatabaseListView, FileStoreListView

app_name = namespace


class StorageReverseNames:
    """Reverse view names for the storage app's console pages."""

    namespace = namespace

    database_detailview = to_snake_case(DatabaseDetailView.__name__)
    database_listview = to_snake_case(DatabaseListView.__name__)
    file_store_detailview = to_snake_case(FileStoreDetailView.__name__)
    file_store_listview = to_snake_case(FileStoreListView.__name__)


urlpatterns = [
    path("", DatabaseListView.as_view(), name=StorageReverseNames.database_listview),
    path("databases/<str:hashed_id>/", DatabaseDetailView.as_view(), name=StorageReverseNames.database_detailview),
    path("file-stores/", FileStoreListView.as_view(), name=StorageReverseNames.file_store_listview),
    path(
        "file-stores/<str:hashed_id>/",
        FileStoreDetailView.as_view(),
        name=StorageReverseNames.file_store_detailview,
    ),
]
