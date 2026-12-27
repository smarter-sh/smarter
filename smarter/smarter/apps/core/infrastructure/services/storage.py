"""
The storage service: private object storage, for files that only certain people may download.

The environment's public bucket serves the web console and the chat widget through the CDN, so anyone can read what is
in it. A file that belongs to a person, such as the archive of a user's data export, needs private storage. Nobody can
read a private object without the provider's credentials, except through a presigned URL: a link that works without
credentials until it expires.

**What it provides**

- :class:`StorageService`: the operations, available as :data:`smarter.apps.core.infrastructure.services.infrastructure`
  ``.storage``. The cloud provider implements the primitives, e.g.
  :class:`~smarter.apps.core.infrastructure.providers.aws.storage.S3StorageService`, with the environment's private
  exports bucket, ``smarter_settings.aws_s3_exports_bucket_name``.
- :class:`StorageObject`: the description of an object in a listing.

**How it works**

.. code-block:: python

    from smarter.apps.core.infrastructure.services import infrastructure

    storage = infrastructure.storage
    storage.put_object("data-exports/42/export.zip", content, "application/zip")

    # a link for the owner, which works for a day
    url = storage.presigned_url("data-exports/42/export.zip", expires_in=86400, filename="export.zip")

    storage.delete_object("data-exports/42/export.zip")

**Rules**

- **A presigned URL is a credential.** Anyone who has it can download the object, so the platform gives it only to
  someone who may read the file.
- **A presigned URL works for seven days at most** (:data:`MAX_PRESIGNED_URL_SECONDS`).

For the storage of an operator, rather than of the platform, see
:mod:`smarter.apps.core.infrastructure.services.remote_storage`.
"""

from abc import abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..const import InfrastructureServiceNames
from ..exceptions import StorageServiceError
from .base import InfrastructureService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

MAX_PRESIGNED_URL_SECONDS = 7 * 24 * 60 * 60
"""The longest lifetime of a presigned URL, in seconds: seven days, which is the maximum of AWS S3."""


@dataclass(frozen=True)
class StorageObject:
    """
    An object of the private storage, as a listing describes it, without its contents.

    :meth:`StorageService.list_objects` returns one for each object, for example to show the files of a folder or to add
    up their sizes. Pass its ``key`` to :meth:`StorageService.get_object` to read the contents.

    **Fields**

    - ``key``: the complete key of the object, including the prefix that was listed, e.g.
      ``data-exports/42/export.zip``.
    - ``size``: the size, in bytes.
    - ``last_modified``: the time at which the object was last written. It is ignored when two objects are compared, and
      its default, the start of 1970, means that the time is unknown.
    """

    key: str
    size: int
    """The size of the object, in bytes."""
    last_modified: datetime = field(default=datetime(1970, 1, 1, tzinfo=timezone.utc), compare=False)
    """The time at which the object was last written.

    The start of 1970 means that it is unknown.
    """


class StorageService(InfrastructureService):
    """
    The platform's private file storage in the cloud, for files that belong to somebody.

    It stores, among others, the archives of data exports, the files and images of conversations, the files of
    FileStores and the backups of App Builder's databases. Nobody can open one of them by its address. The platform
    reads it on a person's behalf, or gives the person a presigned URL (:meth:`presigned_url`), which works for a
    limited time.

    A file in it is an *object*, identified by its key, a path such as ``data-exports/42/export.zip``. There are no real
    folders. Saving an object under an existing key replaces the old one. Save content that is in memory with
    :meth:`put_object`, and a file on disk with :meth:`put_file`.

    The cloud provider creates the service, and :data:`smarter.apps.core.infrastructure.services.infrastructure`
    ``.storage`` returns it. A subclass implements :attr:`bucket` and the abstract methods whose names begin with an
    underscore. The operations check that the service is ready, translate the errors and write the log.

    :param provider_name: The name of the provider, e.g. ``aws``.
    """

    service_name = InfrastructureServiceNames.STORAGE
    error_class = StorageServiceError

    # --------------------------------------------------------------------------
    # primitives, which a provider implements
    # --------------------------------------------------------------------------
    @property
    @abstractmethod
    def bucket(self) -> str:
        """The name of the private bucket, or its equivalent, that holds the objects."""

    @abstractmethod
    def _put_object(self, key: str, content: bytes, content_type: str) -> None:
        """
        Save an object, and replace any object that has the same key.

        :param key: The object's key.
        :param content: The contents.
        :param content_type: The MIME type.
        """

    @abstractmethod
    def _presigned_url(self, key: str, expires_in: int, filename: Optional[str]) -> str:
        """
        Return a URL that downloads an object until it expires.

        :param key: The object's key.
        :param expires_in: The lifetime of the URL, in seconds.
        :param filename: The name under which the browser saves the file, as an attachment, or None for the provider's
            default.
        :returns: The URL.
        """

    @abstractmethod
    def _get_object(self, key: str) -> bytes:
        """
        Return the contents of an object.

        :param key: The object's key.
        :returns: The contents.
        :raises Exception: If the object does not exist.
        """

    @abstractmethod
    def _delete_object(self, key: str) -> None:
        """
        Delete an object.

        Deleting one that does not exist is not an error.

        :param key: The object's key.
        """

    @abstractmethod
    def _put_file(self, key: str, path: Path, content_type: str) -> None:
        """
        Save a file as an object, without loading the whole file into memory if the provider permits it.

        :param key: The object's key.
        :param path: The path of the file.
        :param content_type: The MIME type.
        """

    @abstractmethod
    def _list_objects(self, prefix: str) -> Iterator[StorageObject]:
        """
        Yield the objects whose key begins with a prefix.

        :param prefix: The prefix.
        :returns: The objects, ordered by key.
        """

    @abstractmethod
    def _copy_object(self, key: str, new_key: str) -> None:
        """
        Copy an object to another key of the same bucket.

        :param key: The object's key.
        :param new_key: The key of the copy.
        """

    # --------------------------------------------------------------------------
    # operations
    # --------------------------------------------------------------------------
    def put_object(self, key: str, content: bytes, content_type: str = "application/octet-stream") -> None:
        """
        Save a private object.

        :param key: The object's key, e.g. ``data-exports/42/export.zip``.
        :param content: The object's contents.
        :param content_type: The object's MIME type, e.g. ``application/zip``.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If the object cannot be saved.
        """
        self.require_ready()
        with self.operation("put_object"):
            self._put_object(key, content, content_type)
        logger.info(
            "saved %s (%s bytes) to %s",
            key,
            len(content),
            self.bucket,
        )

    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        """
        Save a file as a private object.

        The file may be larger than the available memory.

        :param key: The object's key.
        :param path: The path of the file.
        :param content_type: The object's MIME type.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If the object cannot be saved.
        """
        self.require_ready()
        with self.operation("put_file"):
            self._put_file(key, path, content_type)
        logger.info("saved %s (%s bytes) to %s", key, path.stat().st_size, self.bucket)

    def list_objects(self, prefix: str) -> list[StorageObject]:
        """
        Return the private objects whose key begins with a prefix, e.g. those of a folder.

        :param prefix: The prefix. For a folder, end it with ``/``, so that ``data/1/`` does not match ``data/10/``.
        :returns: The objects, ordered by key.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If the objects cannot be listed.
        """
        self.require_ready()
        with self.operation("list_objects"):
            objects = list(self._list_objects(prefix))
        return objects

    def copy_object(self, key: str, new_key: str) -> None:
        """
        Copy a private object to another key.

        :param key: The object's key.
        :param new_key: The copy's key.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If it cannot be copied.
        """
        self.require_ready()
        with self.operation("copy_object"):
            self._copy_object(key, new_key)
        logger.info("copied %s to %s in %s", key, new_key, self.bucket)

    def presigned_url(self, key: str, expires_in: int, filename: Optional[str] = None) -> str:
        """
        Return a URL that downloads a private object, without credentials, until it expires.

        Anyone who has the URL can download the object until then, so give it only to someone who may read the file.

        :param key: The object's key. Whether the object exists is not checked.
        :param expires_in: The lifetime of the URL, in seconds, at most :data:`MAX_PRESIGNED_URL_SECONDS`.
        :param filename: The name under which the browser saves the file, or None for the provider's default.
        :returns: The URL.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If ``expires_in`` is out of range, or the URL cannot be created.
        """
        if expires_in < 1 or expires_in > MAX_PRESIGNED_URL_SECONDS:
            raise StorageServiceError(
                f"A presigned url lasts between 1 and {MAX_PRESIGNED_URL_SECONDS} seconds, not {expires_in}."
            )
        self.require_ready()
        with self.operation("presigned_url"):
            url = self._presigned_url(key, expires_in, filename)
        logger.info(
            "made a url for %s that expires in %s seconds",
            key,
            expires_in,
        )
        return url

    def get_object(self, key: str) -> bytes:
        """
        Return the contents of a private object.

        :param key: The object's key.
        :returns: The contents.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If the object cannot be read, e.g. because it does not exist.
        """
        self.require_ready()
        with self.operation("get_object"):
            content = self._get_object(key)
        logger.info("read %s (%s bytes) from %s", key, len(content), self.bucket)
        return content

    def delete_object(self, key: str) -> None:
        """
        Delete a private object, if it exists.

        :param key: The object's key.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises StorageServiceError: If the object cannot be deleted.
        """
        self.require_ready()
        with self.operation("delete_object"):
            self._delete_object(key)
        logger.info("deleted %s from %s", key, self.bucket)


__all__ = ["MAX_PRESIGNED_URL_SECONDS", "StorageObject", "StorageService"]
