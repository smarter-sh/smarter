"""
Provision the storage of a Database or FileStore.

:func:`provide` is called whenever a resource might lack its storage: when its manifest is applied, and when it is
created by cloning another. It does nothing if the storage already exists.
"""

from typing import Union

from django.utils import timezone

from .databases import is_complete
from .files import folder_of
from .models import Database, FileStore, StoredData
from .tasks.queue import queue_provision_database


def provide_database(database: Database) -> None:
    """
    Queue the creation of a Database's database, unless it is already complete.

    The status of the Database is pending until a Celery worker has created the database.

    :param database: The Database, which must already be saved.
    """
    if is_complete(database):
        return
    if database.status != StoredData.StatusChoices.PENDING:
        database.status = StoredData.StatusChoices.PENDING
        database.status_reason = ""
        database.save()
    queue_provision_database(database.pk)


def provide_file_store(file_store: FileStore) -> None:
    """
    Assign a folder to a FileStore, unless it already has one, and mark the FileStore as ready.

    No request to object storage is necessary, because a folder is only a key prefix, and needs no explicit creation.

    :param file_store: The FileStore, which must already be saved.
    """
    if file_store.is_ready and file_store.folder:
        return
    file_store.folder = folder_of(file_store)
    file_store.status = StoredData.StatusChoices.READY
    file_store.status_reason = ""
    file_store.last_used_at = timezone.now()
    file_store.data_deleted_at = None
    file_store.final_backup = ""
    file_store.save()


def provide(stored: Union[Database, FileStore]) -> None:
    """
    Provision the storage of a resource, if it does not exist.

    The database of a Database is created asynchronously, whereas a FileStore is ready immediately.

    :param stored: The Database or FileStore, which must already be saved.
    """
    if isinstance(stored, Database):
        provide_database(stored)
    else:
        provide_file_store(stored)


__all__ = ["provide"]
