"""Have what a Database or a FileStore needs created, whether its manifest was applied or it was cloned."""

from typing import Union

from django.utils import timezone

from .databases import is_complete
from .files import folder_of
from .models import Database, FileStore, StoredData
from .tasks.queue import queue_provision_database


def provide_database(database: Database) -> None:
    """
    Have a worker create a Database's database, unless it exists.

    :param database: The Database, which is saved.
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
    Give a FileStore its folder, which exists as soon as a file is in it.

    :param file_store: The FileStore, which is saved.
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
    Create what a resource needs, or have a worker create it, if it doesn't have it.

    :param stored: The Database or the FileStore, which is saved.
    """
    if isinstance(stored, Database):
        provide_database(stored)
    else:
        provide_file_store(stored)


__all__ = ["provide"]
