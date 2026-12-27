"""
The remote storage service: how Smarter reads files from storage that an operator owns, with the operator's permission.

A FileLibraryPlugin (ADR-040) lets an LLM show an organization's images and documents. The organization keeps the files
in its own storage, e.g. an S3 bucket in its own AWS account, and Smarter never copies them. It needs only to list the
files, and to give a person's browser a short-lived link to one of them.

**What it provides**

- :class:`RemoteStorageService`: the operations, available as
  :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.remote_storage``. The cloud provider implements
  the primitives, e.g. :class:`~smarter.apps.core.infrastructure.providers.aws.remote_storage.S3RemoteStorageService`.
- :class:`RemoteBucket` and :class:`RemoteCdn`: where the files are, and what authorizes Smarter to read them.
- :class:`RemoteFile`: a file in a listing.

**How it works**

The operator creates a role in their own account that trusts the platform's role, on the condition of an external id
that Smarter generates for each plugin. Smarter assumes the role when it needs to read the bucket, so no access key is
stored.

.. code-block:: python

    from smarter.apps.core.infrastructure.services import infrastructure
    from smarter.apps.core.infrastructure.services.remote_storage import RemoteBucket

    bucket = RemoteBucket(
        name="acme-training",
        region="us-east-1",
        role_arn="arn:aws:iam::123456789012:role/smarter-file-library",
        external_id="smarter-3f1c...",
    )
    files = infrastructure.remote_storage.list_files(bucket, prefix="slides/")
    url = infrastructure.remote_storage.download_url(bucket, files[0].key, expires_in=300)

If a content delivery network serves the bucket, :meth:`RemoteStorageService.cdn_url` creates the link instead, signed
with the operator's private key.

**Rules**

- **A download URL is a credential**, so it is never logged. It works for 15 minutes at most
  (:data:`MAX_DOWNLOAD_URL_SECONDS`).
- **A listing contains at most** :data:`MAX_REMOTE_FILES` **files.** The rest of a larger library is omitted.
"""

from abc import abstractmethod
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import RemoteStorageServiceError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .base import InfrastructureService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

MAX_REMOTE_FILES = 10000
"""The maximum number of files in one listing.

The rest of a larger library is omitted.
"""

MAX_DOWNLOAD_URL_SECONDS = 15 * 60
"""
The longest lifetime of a download URL, in seconds: fifteen minutes.

A URL stops working when the credentials that signed it expire, and those of an operator's role last fifteen minutes,
the shortest time that AWS permits. This is sufficient, because the browser opens the URL as soon as it receives it.
"""


class RemoteBucket(BaseModel):
    """
    A storage bucket that another organization owns, and the permission that it gave Smarter to read it.

    A bucket is a container for files in a cloud. For example, a training company keeps its slides in the bucket
    ``acme-training`` in its own AWS account. To let its chatbot use them, it creates a role that may read the bucket
    and that Smarter may assume. A ``RemoteBucket`` contains the name of the bucket together with that role. A bucket
    without a role is the platform's own, which Smarter reads with its own credentials.

    A FileLibraryPlugin creates an instance from its configuration each time that it lists files or creates a link.
    Instances cannot be changed, and can be used as the keys of a dict. The AWS implementation caches the credentials of
    each bucket's role in this way.

    **Fields**

    - ``name``: the bucket's name.
    - ``region``: the bucket's region, e.g. ``us-east-1``. It may be None only for the platform's own bucket.
    - ``role_arn``: the role in the operator's account that Smarter assumes, or None for the platform's own bucket.
    - ``external_id``: the value that the role's trust policy requires. It prevents another user of Smarter who knows
      the role's ARN from reading the bucket with it. It is None if there is no role.
    """

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="The bucket's name.")
    region: Optional[str] = Field(
        ...,
        description=(
            "The bucket's region, e.g. us-east-1. None only for the platform's own bucket, which is then in the "
            "region of the platform's AWS session."
        ),
    )
    role_arn: Optional[str] = Field(
        default=None,
        description="The ARN of the role in the operator's account that Smarter assumes, or None for its own bucket.",
    )
    external_id: Optional[str] = Field(
        default=None, description="The external id that the role's trust policy requires, or None without a role."
    )


class RemoteFile(BaseModel):
    """
    A file in storage that Smarter reads but does not own, as a listing describes it, without its contents.

    The remote storage service creates one for each file of a bucket, and the cloud drives of a FileLibraryPlugin, such
    as Google Drive, Dropbox and OneDrive, create one for each file of a folder. The plugin searches the list, and
    describes the matching files to the LLM.

    **Fields**

    - ``key``: the file's key in a bucket, or its path within the folder of a cloud drive, e.g. ``slides/week-1.pdf``.
    - ``size``: the size in bytes. It is 0 if the storage does not report it.
    - ``last_modified``: the time at which the file was last written.
    - ``id``: the cloud drive's own id of the file, which is required to open it. It is None for a file in a bucket,
      which its key identifies.
    - ``content_type``: the MIME type that the storage reports, or None, in which case the file's extension determines
      the type.
    """

    model_config = ConfigDict(frozen=True)

    key: str = Field(
        ..., description="The file's key, e.g. slides/week-1.pdf: in a cloud drive, its path in the folder."
    )
    size: int = Field(..., description="The file's size, in bytes, or 0 when the storage doesn't say.")
    last_modified: datetime = Field(..., description="When the file was last written.")
    id: Optional[str] = Field(
        default=None, description="The cloud drive's id of the file, by which Smarter opens it, or None in a bucket."
    )
    content_type: Optional[str] = Field(
        default=None,
        description="The content type that the storage reports, e.g. application/pdf, or None to go by the extension.",
    )


class RemoteCdn(BaseModel):
    """
    A content delivery network (CDN) that serves an operator's bucket, e.g. an AWS CloudFront distribution.

    A FileLibraryPlugin whose bucket has a CDN creates one from its configuration, and passes it to
    ``RemoteStorageService.cdn_url()``. The operator generates a key pair, gives the public key to the CDN, and stores
    the private key in Smarter. Smarter signs each link with the private key, and the CDN verifies the signature.

    **Fields**

    - ``domain``: the CDN's domain, e.g. ``files.example.com``.
    - ``key_pair_id``: the CDN's id of the public key that verifies the links.
    - ``private_key``: the private key, in PEM format. It is a ``SecretStr``, so it does not appear in a log or in the
      text representation of the model.
    """

    model_config = ConfigDict(frozen=True)

    domain: str = Field(..., description="The CDN's domain, e.g. files.example.com.")
    key_pair_id: str = Field(..., description="The id of the CDN's public key, e.g. a CloudFront key's id.")
    private_key: SecretStr = Field(..., description="The PEM private key that signs the CDN's urls.")


class RemoteStorageService(InfrastructureService):
    """
    Access to an operator's own storage: lists files, and creates short-lived links to them.

    The cloud provider creates the service, and :data:`smarter.apps.core.infrastructure.services.infrastructure`
    ``.remote_storage`` returns it. The FileLibraryPlugin is its main user. It calls :meth:`list_files` to find the
    files that match a request, and :meth:`download_url` or :meth:`cdn_url` when a person opens one.

    The service cannot write to the storage, and does not return the contents of a file: the person's browser downloads
    the file directly from the operator's storage.

    A subclass implements the abstract methods whose names begin with an underscore. The operations check the limits,
    translate the errors and write the log.

    :param provider_name: The name of the provider, e.g. ``aws``.
    """

    service_name = InfrastructureServiceNames.REMOTE_STORAGE
    error_class = RemoteStorageServiceError

    # --------------------------------------------------------------------------
    # primitives, which a provider implements
    # --------------------------------------------------------------------------
    @abstractmethod
    def _list_files(self, bucket: RemoteBucket, prefix: str, limit: int) -> list[RemoteFile]:
        """
        List the files whose keys begin with a prefix.

        An entry that represents a folder is omitted.

        :param bucket: The bucket, and the role that authorizes Smarter to read it.
        :param prefix: The prefix, or empty for all the files.
        :param limit: The maximum number of files to return.
        :returns: The files, ordered by key.
        """

    @abstractmethod
    def _download_url(
        self, bucket: RemoteBucket, key: str, expires_in: int, filename: Optional[str], inline: bool
    ) -> str:
        """
        Return a URL that downloads a file until it expires.

        :param bucket: The bucket, and the role that authorizes Smarter to read it.
        :param key: The file's key.
        :param expires_in: The lifetime of the URL, in seconds.
        :param filename: The name that the browser gives the file, or None for the provider's default.
        :param inline: True to display the file in the browser, or False to save it.
        :returns: The URL.
        """

    @abstractmethod
    def _cdn_url(self, cdn: RemoteCdn, key: str, expires_in: int) -> str:
        """
        Return a URL of a CDN that downloads a file until it expires, signed with the CDN's private key.

        :param cdn: The CDN, and the key that signs its URLs.
        :param key: The file's key, which is also its path on the CDN.
        :param expires_in: The lifetime of the URL, in seconds.
        :returns: The signed URL.
        """

    # --------------------------------------------------------------------------
    # operations
    # --------------------------------------------------------------------------
    def list_files(self, bucket: RemoteBucket, prefix: str = "", limit: int = MAX_REMOTE_FILES) -> list[RemoteFile]:
        """
        List the files of a bucket whose keys begin with a prefix.

        :param bucket: The bucket, and the role that authorizes Smarter to read it.
        :param prefix: The prefix, e.g. ``slides/``, or empty for all the files.
        :param limit: The maximum number of files to return. A value above :data:`MAX_REMOTE_FILES` is reduced to it.
        :returns: The files, ordered by key.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises RemoteStorageServiceError: If the role cannot be assumed, or the bucket cannot be listed.
        """
        limit = min(limit, MAX_REMOTE_FILES)
        self.require_ready()
        with self.operation("list_files"):
            files = self._list_files(bucket, prefix, limit)
        logger.info(
            "listed %s file(s) of bucket %s under prefix %s",
            len(files),
            bucket.name,
            prefix or "(none)",
        )
        return files

    def download_url(
        self,
        bucket: RemoteBucket,
        key: str,
        expires_in: int,
        filename: Optional[str] = None,
        inline: bool = True,
    ) -> str:
        """
        Return a URL that downloads a file of a bucket, without credentials, until it expires.

        The URL is itself a credential, because anyone who has it can download the file until it expires. It is never
        logged, and is given only to the browser of the person who opened a FileLibraryPlugin's link.

        :param bucket: The bucket, and the role that authorizes Smarter to read it.
        :param key: The file's key.
        :param expires_in: The lifetime of the URL, in seconds, at most :data:`MAX_DOWNLOAD_URL_SECONDS`.
        :param filename: The name that the browser gives the file, or None for the provider's default.
        :param inline: True to display the file in the browser, e.g. an image, or False to save it. It has an effect
            only if ``filename`` is given.
        :returns: The URL.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises RemoteStorageServiceError: If ``expires_in`` is out of range, or the URL cannot be created.
        """
        if expires_in < 1 or expires_in > MAX_DOWNLOAD_URL_SECONDS:
            raise RemoteStorageServiceError(
                f"A download url lasts between 1 and {MAX_DOWNLOAD_URL_SECONDS} seconds, not {expires_in}."
            )
        self.require_ready()
        with self.operation("download_url"):
            url = self._download_url(bucket, key, expires_in, filename, inline)
        logger.info(
            "made a download url for a file of bucket %s that expires in %s seconds",
            bucket.name,
            expires_in,
        )
        return url

    def cdn_url(self, cdn: RemoteCdn, key: str, expires_in: int) -> str:
        """
        Return a URL of a CDN in front of a bucket that downloads a file until it expires.

        The URL is signed locally with the CDN's private key. No request is sent and no role is assumed, so the service
        does not need to be ready. The URL is a credential, and is never logged.

        :param cdn: The CDN, and the key that signs its URLs.
        :param key: The file's key, which is also its path on the CDN.
        :param expires_in: The lifetime of the URL, in seconds, at most :data:`MAX_DOWNLOAD_URL_SECONDS`.
        :returns: The URL.
        :raises RemoteStorageServiceError: If ``expires_in`` is out of range, or the private key cannot be used.
        """
        if expires_in < 1 or expires_in > MAX_DOWNLOAD_URL_SECONDS:
            raise RemoteStorageServiceError(
                f"A download url lasts between 1 and {MAX_DOWNLOAD_URL_SECONDS} seconds, not {expires_in}."
            )
        with self.operation("cdn_url"):
            url = self._cdn_url(cdn, key, expires_in)
        logger.info(
            "made a url of CDN %s that expires in %s seconds",
            cdn.domain,
            expires_in,
        )
        return url


__all__ = [
    "MAX_DOWNLOAD_URL_SECONDS",
    "MAX_REMOTE_FILES",
    "RemoteBucket",
    "RemoteCdn",
    "RemoteFile",
    "RemoteStorageService",
]
