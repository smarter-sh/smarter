"""
API endpoints for the web console's Database and FileStore lists.

For each kind, one endpoint returns a page of the list, and three others clone, rename and delete a resource. They are
routed under ``/api/web/storage/`` (:mod:`smarter.apps.backoffice.storage.api.web.urls`).
"""

from typing import TYPE_CHECKING, Any

from django.db import models, transaction

from smarter.apps.backoffice.storage.manifest.brokers.database import SAMDatabaseBroker
from smarter.apps.backoffice.storage.manifest.brokers.file_store import (
    SAMFileStoreBroker,
)
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.storage.provide import provide
from smarter.apps.backoffice.storage.serializers import (
    DatabaseSerializer,
    FileStoreSerializer,
)
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS

if TYPE_CHECKING:
    from smarter.apps.core.account.models import UserProfile

SORT_FIELDS = {**DEFAULT_SORT_FIELDS, "sizeBytes": "size_bytes", "lastUsedAt": "last_used_at", "status": "status"}
"""The sortable columns of both lists, mapped to the model fields by which they are sorted."""


class StoredDataCloneView(SmarterListApiCloneView):
    """
    Clone a Database or FileStore.

    The clone has the same size limit and lifecycle as the original, but none of its data.
    """

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Clone the resource, and provision new, empty storage for the clone.

        :param user_profile: The owner of the clone.
        :param row: The resource to clone.
        :param new_name: The name of the clone.
        :returns: The clone.
        """
        with transaction.atomic():
            clone: Any = super().clone_row(user_profile, row, new_name)
            provide(clone)
        return clone


class StoredDataDeleteView(SmarterListApiDeleteView):
    """Delete a Database or FileStore, unless other resources depend on it."""

    broker_class: Any

    def delete_row(self, row: models.Model) -> str:
        """
        Delete the resource.

        Its data is deleted asynchronously by a Celery worker, after a final backup.

        :param row: The resource.
        :returns: The confirmation message.
        :raises SmarterListActionRefusedError: If other resources depend on it.
        """
        names = []
        for kind, dependents in self.broker_class.dependents(row):
            for name in dependents.values_list("name", flat=True):
                names.append(f"{kind} {name}")
        if names:
            raise SmarterListActionRefusedError(
                f"{self.label} {getattr(row, 'name')} cannot be deleted while other resources use it: "
                f"{', '.join(sorted(names))}."
            )
        return super().delete_row(row)


class DatabaseListApiView(SmarterListApiView):
    """Return a page of the Databases that the user owns, that are shared with the user, or both."""

    model = Database
    serializer_class = DatabaseSerializer
    listview_cache_kind = "Database"
    listview_label = "Databases"
    sort_fields = SORT_FIELDS
    select_related = ("connection", "owner_password")


class DatabaseListApiActionMixin(SmarterListApiActionView):
    """Configuration shared by the clone, rename and delete endpoints for Databases."""

    model = Database
    serializer_class = DatabaseSerializer
    id_kwarg = "database_id"
    broker_class = SAMDatabaseBroker


class DatabaseListApiCloneView(DatabaseListApiActionMixin, StoredDataCloneView):
    """Create an empty Database with the size limit and lifecycle of one that the user has permission to read."""


class DatabaseListApiDeleteView(DatabaseListApiActionMixin, StoredDataDeleteView):
    """Delete a Database that the user owns, together with its data."""


class DatabaseListApiRenameView(DatabaseListApiActionMixin, SmarterListApiRenameView):
    """
    Rename a Database that the user owns.

    The database on the server is neither renamed nor moved.
    """


class FileStoreListApiView(SmarterListApiView):
    """Return a page of the FileStores that the user owns, that are shared with the user, or both."""

    model = FileStore
    serializer_class = FileStoreSerializer
    listview_cache_kind = "FileStore"
    listview_label = "File stores"
    sort_fields = SORT_FIELDS


class FileStoreListApiActionMixin(SmarterListApiActionView):
    """Configuration shared by the clone, rename and delete endpoints for FileStores."""

    model = FileStore
    serializer_class = FileStoreSerializer
    id_kwarg = "file_store_id"
    broker_class = SAMFileStoreBroker


class FileStoreListApiCloneView(FileStoreListApiActionMixin, StoredDataCloneView):
    """Create an empty FileStore with the size limit and lifecycle of one that the user has permission to read."""


class FileStoreListApiDeleteView(FileStoreListApiActionMixin, StoredDataDeleteView):
    """Delete a FileStore that the user owns, together with its files."""


class FileStoreListApiRenameView(FileStoreListApiActionMixin, SmarterListApiRenameView):
    """
    Rename a FileStore that the user owns.

    The files are not moved.
    """
