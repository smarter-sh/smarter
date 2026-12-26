"""
Store the files of FileStores in the platform's private bucket (ADR-054).

Each FileStore has its own folder in the bucket. Its size limit is enforced here, before a file is saved. A file that is
about to be replaced or deleted is first copied to a separate location, where it is retained for 30 days, so that a
mistake made by an LLM can be reversed.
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

    :param file_store: The FileStore, which must already be saved.
    :returns: The key prefix of the folder, without a trailing slash.
    """
    return f"{FILES_PREFIX}/{file_store.pk}"


def folder_size(folder: str) -> int:
    """
    Return the total size of the files in a folder.

    :param folder: The key prefix of the folder.
    :returns: The size, in bytes.
    """
    return sum(stored.size for stored in infrastructure.storage.list_objects(f"{folder}/"))


def deleted_folder_of(folder: str) -> str:
    """
    Return the folder in which the deleted files of a FileStore are retained for 30 days.

    :param folder: The folder of the FileStore, e.g. ``app-storage/files/7``.
    :returns: The corresponding folder for deleted files, e.g. ``app-storage/deleted/files/7``.
    """
    return f"{DELETED_PREFIX}/{folder.removeprefix('app-storage/')}"


def ready_folder(file_store: FileStore) -> str:
    """
    Return the folder of a FileStore, after verifying that the FileStore is usable.

    :param file_store: The FileStore.
    :returns: The key prefix of the folder.
    :raises AppStorageRefusedError: If the FileStore is not ready, e.g. because its files were deleted at the end of its
        lifecycle.
    """
    if not file_store.is_ready or not file_store.folder:
        raise AppStorageRefusedError(f"The file store {file_store.name} can't be used: it is {file_store.status}.")
    return file_store.folder


def clean_path(path: str) -> str:
    """
    Validate and normalize the path of a file, to prevent access outside its FileStore.

    :param path: The path provided by the LLM, e.g. ``forms/visit-7.txt``.
    :returns: The path, without surrounding whitespace or a leading slash.
    :raises AppStorageRefusedError: If the path is too long, or contains an empty, ``.`` or ``..`` segment, a backslash,
        or a non-printable character.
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
    List the files in the folder of a FileStore, regardless of the FileStore's status.

    :param folder: The key prefix of the folder.
    :returns: The files. The ``key`` of each is its path relative to the folder.
    """
    prefix = f"{folder}/"
    files = []
    for stored in infrastructure.storage.list_objects(prefix):
        path = stored.key.removeprefix(prefix)
        files.append(RemoteFile(key=path, size=stored.size, last_modified=stored.last_modified))
    return files


def list_files(file_store: FileStore) -> list[RemoteFile]:
    """
    List the files in a FileStore.

    :param file_store: The FileStore.
    :returns: The files. The ``key`` of each is its path relative to the FileStore's folder.
    :raises AppStorageRefusedError: If the FileStore is not usable.
    """
    return files_in(ready_folder(file_store))


def keep_a_copy(folder: str, path: str) -> None:
    """
    Copy a file to the folder for deleted files, before it is replaced or deleted.

    The copy is retained for 30 days.

    :param folder: The folder of the FileStore.
    :param path: The path of the file, relative to the folder.
    """
    infrastructure.storage.copy_object(f"{folder}/{path}", f"{deleted_folder_of(folder)}/{path}")


def save_file(file_store: FileStore, path: str, content: bytes, content_type: str) -> bool:
    """
    Save a file in a FileStore, replacing any existing file with the same path.

    :param file_store: The FileStore.
    :param path: The path of the file, relative to the FileStore's folder.
    :param content: The contents of the file.
    :param content_type: The MIME type of the file, e.g. ``text/plain``.
    :returns: True if an existing file was replaced.
    :raises AppStorageRefusedError: If the path is invalid, the FileStore is not usable, or the file would exceed the
        FileStore's size limit.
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

    A copy is retained for 30 days.

    :param file_store: The FileStore.
    :param path: The path of the file, relative to the FileStore's folder.
    :raises AppStorageRefusedError: If the path is invalid, the file does not exist, or the FileStore is not usable.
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
    Return a presigned URL for downloading a file from a FileStore.

    The URL grants access to anyone who holds it until it expires, so it must never be logged.

    :param file_store: The FileStore.
    :param path: The path of the file, relative to the FileStore's folder.
    :param expires_in: The lifetime of the URL, in seconds.
    :returns: The presigned URL.
    :raises AppStorageRefusedError: If the path is invalid, or the FileStore is not usable.
    """
    folder = ready_folder(file_store)
    path = clean_path(path)
    filename = os.path.basename(path).replace('"', "")
    return infrastructure.storage.presigned_url(f"{folder}/{path}", expires_in=expires_in, filename=filename)


def remove(folder: str) -> str:
    """
    Move all of the files of a FileStore to the folder in which deleted files are retained for 30 days.

    The function is idempotent, so it can be retried after a partial failure.

    :param folder: The folder of the FileStore.
    :returns: The folder to which the files were moved, or an empty string if there were none.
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
