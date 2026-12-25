"""
An app's files, in a folder of the platform's private bucket of their own (ADR-054).

A FileStore's limit is checked here, before a file is saved. A file that is replaced or deleted is first copied to where
deleted files are kept for a month, so an LLM's mistake can be undone.
"""

import os

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.remote_storage import RemoteFile
from smarter.lib import logging

from .const import DELETED_PREFIX, FILES_PREFIX, MAX_FILE_PATH_LENGTH, MEGABYTE
from .exceptions import AppStorageRefusedError
from .models import FileStore

logger = logging.getSmarterLogger(__name__)


def folder_of(file_store: FileStore) -> str:
    """
    Return the folder of a FileStore in the private bucket, e.g. ``app-storage/files/7``.

    :param file_store: The FileStore, which is saved.
    :returns: The folder.
    """
    return f"{FILES_PREFIX}/{file_store.pk}"


def folder_size(folder: str) -> int:
    """
    Return how many bytes the files of a folder take up.

    :param folder: The folder.
    :returns: The bytes.
    """
    return sum(stored.size for stored in infrastructure.storage.list_objects(f"{folder}/"))


def deleted_folder_of(folder: str) -> str:
    """
    Return where the deleted files of a folder are kept for a month.

    :param folder: The FileStore's folder, e.g. ``app-storage/files/7``.
    :returns: The folder, e.g. ``app-storage/deleted/files/7``.
    """
    return f"{DELETED_PREFIX}/{folder.removeprefix('app-storage/')}"


def ready_folder(file_store: FileStore) -> str:
    """
    Return the folder of a FileStore that can be used.

    :param file_store: The FileStore.
    :returns: Its folder.
    :raises AppStorageRefusedError: If it can't be used, e.g. its lifecycle ended and its files were deleted.
    """
    if not file_store.is_ready or not file_store.folder:
        raise AppStorageRefusedError(f"The file store {file_store.name} can't be used: it is {file_store.status}.")
    return file_store.folder


def clean_path(path: str) -> str:
    """
    Return a file's path inside its FileStore, once it is known to stay there.

    :param path: The path that the LLM gave, e.g. ``forms/visit-7.txt``.
    :returns: The path, without a slash at its start.
    :raises AppStorageRefusedError: If it isn't a plain path to a file.
    """
    cleaned = path.strip().removeprefix("/")
    parts = cleaned.split("/")
    is_plain = cleaned.isprintable() and "\\" not in cleaned and len(cleaned) <= MAX_FILE_PATH_LENGTH
    climbs = any(part.strip() in ("", ".", "..") for part in parts)
    if not is_plain or climbs:
        raise AppStorageRefusedError(
            f"The path must be a plain one, e.g. forms/visit-7.txt, of at most {MAX_FILE_PATH_LENGTH} characters."
        )
    return cleaned


def files_in(folder: str) -> list[RemoteFile]:
    """
    List the files in a FileStore's folder, whatever the FileStore's status is.

    :param folder: The FileStore's folder.
    :returns: The files, by their paths inside the folder.
    """
    prefix = f"{folder}/"
    files = []
    for stored in infrastructure.storage.list_objects(prefix):
        path = stored.key.removeprefix(prefix)
        files.append(RemoteFile(key=path, size=stored.size, last_modified=stored.last_modified))
    return files


def list_files(file_store: FileStore) -> list[RemoteFile]:
    """
    List a FileStore's files, by their paths inside it.

    :param file_store: The FileStore.
    :returns: The files.
    :raises AppStorageRefusedError: If the FileStore can't be used.
    """
    return files_in(ready_folder(file_store))


def keep_a_copy(folder: str, path: str) -> None:
    """
    Copy a file that is about to be replaced or deleted to where deleted files are kept for a month.

    :param folder: The FileStore's folder.
    :param path: The file's path inside it.
    """
    infrastructure.storage.copy_object(f"{folder}/{path}", f"{deleted_folder_of(folder)}/{path}")


def save_file(file_store: FileStore, path: str, content: bytes, content_type: str) -> bool:
    """
    Save a file in a FileStore, in place of the one that has its path, if any.

    :param file_store: The FileStore.
    :param path: The file's path inside it.
    :param content: What the file holds.
    :param content_type: Its content type, e.g. ``text/plain``.
    :returns: True if it replaced a file.
    :raises AppStorageRefusedError: If the path isn't plain, the FileStore can't be used, or the file doesn't fit.
    """
    folder = ready_folder(file_store)
    path = clean_path(path)
    sizes = {stored.key: stored.size for stored in list_files(file_store)}
    replaced = path in sizes
    others = sum(sizes.values()) - sizes.get(path, 0)
    if others + len(content) > file_store.limit_bytes:
        raise AppStorageRefusedError(
            f"The file doesn't fit: the file store {file_store.name} may hold {file_store.limit_bytes // MEGABYTE} MB. "
            "Delete files that aren't needed any more, or ask its owner for a higher limit."
        )
    if replaced:
        keep_a_copy(folder, path)
    infrastructure.storage.put_object(f"{folder}/{path}", content, content_type)
    logger.info("saved a file of %s bytes in FileStore %s", len(content), file_store.pk)
    return replaced


def delete_file(file_store: FileStore, path: str) -> None:
    """
    Delete a file from a FileStore.

    A copy is kept for a month.

    :param file_store: The FileStore.
    :param path: The file's path inside it.
    :raises AppStorageRefusedError: If there is no such file, or the FileStore can't be used.
    """
    folder = ready_folder(file_store)
    path = clean_path(path)
    if path not in {stored.key for stored in list_files(file_store)}:
        raise AppStorageRefusedError(f"There is no file {path} in the file store {file_store.name}.")
    keep_a_copy(folder, path)
    infrastructure.storage.delete_object(f"{folder}/{path}")
    logger.info("deleted a file of FileStore %s", file_store.pk)


def download_url(file_store: FileStore, path: str, expires_in: int) -> str:
    """
    Return a url that downloads one of a FileStore's files for a short time. It is a credential, so it is never logged.

    :param file_store: The FileStore.
    :param path: The file's path inside it.
    :param expires_in: How many seconds the url works.
    :returns: The url.
    :raises AppStorageRefusedError: If the path isn't plain, or the FileStore can't be used.
    """
    folder = ready_folder(file_store)
    path = clean_path(path)
    filename = os.path.basename(path).replace('"', "")
    return infrastructure.storage.presigned_url(f"{folder}/{path}", expires_in=expires_in, filename=filename)


def remove(folder: str) -> str:
    """
    Move a FileStore's files to where deleted files are kept for a month.

    It is safe to run again, e.g. after it failed halfway.

    :param folder: The FileStore's folder.
    :returns: The folder that holds them now, or empty if there were no files.
    """
    storage = infrastructure.storage
    stored_files = list(storage.list_objects(f"{folder}/"))
    if not stored_files:
        return ""
    deleted_folder = deleted_folder_of(folder)
    for stored in stored_files:
        path = stored.key.removeprefix(folder)
        storage.copy_object(stored.key, f"{deleted_folder}{path}")
        storage.delete_object(stored.key)
    logger.info("moved %s files of %s to %s", len(stored_files), folder, deleted_folder)
    return deleted_folder


__all__ = [
    "clean_path",
    "delete_file",
    "download_url",
    "files_in",
    "folder_of",
    "folder_size",
    "list_files",
    "remove",
    "save_file",
]
