"""
The Database and FileStore lists' apis: one page of a list, and the clone, rename and delete actions of its rows.

They are routed in the web console's api, at ``/api/web/storage/`` (:mod:`smarter.apps.backoffice.storage.api.web.urls`),
and the console's lists call them.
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
"""The columns that both lists may be sorted by, and the fields that sort them."""


class StoredDataCloneView(SmarterListApiCloneView):
    """Clone a Database or a FileStore: its limit and its lifecycle, never its data."""

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Copy the resource, and have what the copy needs created.

        :param user_profile: The clone's owner.
        :param row: The resource.
        :param new_name: The clone's name.
        :returns: The clone, which is empty.
        """
        with transaction.atomic():
            clone: Any = super().clone_row(user_profile, row, new_name)
            provide(clone)
        return clone


class StoredDataDeleteView(SmarterListApiDeleteView):
    """Delete a Database or a FileStore, unless other resources use it."""

    broker_class: Any

    def delete_row(self, row: models.Model) -> str:
        """
        Delete the resource.

        A worker then deletes its data, after a final backup.

        :param row: The resource.
        :returns: The message that confirms it.
        :raises SmarterListActionRefusedError: If other resources use it.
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
    """Return one page of the Databases that the user owns, that are shared with them, or both."""

    model = Database
    serializer_class = DatabaseSerializer
    listview_cache_kind = "Database"
    listview_label = "Databases"
    sort_fields = SORT_FIELDS
    select_related = ("connection", "owner_password")


class DatabaseListApiActionMixin(SmarterListApiActionView):
    """The Database list's resource, for its clone, rename and delete apis."""

    model = Database
    serializer_class = DatabaseSerializer
    id_kwarg = "database_id"
    broker_class = SAMDatabaseBroker


class DatabaseListApiCloneView(DatabaseListApiActionMixin, StoredDataCloneView):
    """Make a new, empty Database with the limit and the lifecycle of one that the user may read."""


class DatabaseListApiDeleteView(DatabaseListApiActionMixin, StoredDataDeleteView):
    """Delete a Database that the user owns, and its data."""


class DatabaseListApiRenameView(DatabaseListApiActionMixin, SmarterListApiRenameView):
    """Rename a Database that the user owns.

    Its data stays where it is.
    """


class FileStoreListApiView(SmarterListApiView):
    """Return one page of the FileStores that the user owns, that are shared with them, or both."""

    model = FileStore
    serializer_class = FileStoreSerializer
    listview_cache_kind = "FileStore"
    listview_label = "File stores"
    sort_fields = SORT_FIELDS


class FileStoreListApiActionMixin(SmarterListApiActionView):
    """The FileStore list's resource, for its clone, rename and delete apis."""

    model = FileStore
    serializer_class = FileStoreSerializer
    id_kwarg = "file_store_id"
    broker_class = SAMFileStoreBroker


class FileStoreListApiCloneView(FileStoreListApiActionMixin, StoredDataCloneView):
    """Make a new, empty FileStore with the limit and the lifecycle of one that the user may read."""


class FileStoreListApiDeleteView(FileStoreListApiActionMixin, StoredDataDeleteView):
    """Delete a FileStore that the user owns, and its data."""


class FileStoreListApiRenameView(FileStoreListApiActionMixin, SmarterListApiRenameView):
    """Rename a FileStore that the user owns.

    Its data stays where it is.
    """
