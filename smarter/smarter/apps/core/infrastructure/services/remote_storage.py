"""
The remote storage service: an operator's own object storage, which Smarter reads with the operator's permission.

A FileLibraryPlugin (ADR-040) shows an organization's images and documents from storage that the organization
keeps, e.g. an S3 bucket in its own AWS account. Smarter never copies the files: it lists them, and makes a
short-lived url that opens one. It signs in by assuming a role in the operator's account, which trusts the
platform's own role on the condition of an external id that Smarter generates for each plugin. No access key is
stored.

The platform uses :class:`RemoteStorageService` through
:data:`smarter.apps.core.infrastructure.services.infrastructure` ``.remote_storage``, and the cloud provider implements
it, e.g. :class:`~smarter.apps.core.infrastructure.providers.aws.remote_storage.S3RemoteStorageService`.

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
"""The most files that one listing returns: a library larger than this is listed only in part."""

MAX_DOWNLOAD_URL_SECONDS = 15 * 60
"""
The longest that a download url may last: fifteen minutes.

A url stops working when the credentials that signed it expire, and the role's session lasts fifteen minutes,
the least that AWS allows. A url only has to last until the browser follows the redirect to it.
"""


class RemoteBucket(BaseModel):
    """
    A bucket, and the role in the operator's account through which Smarter reads it.

    A bucket without a role is the platform's own, which Smarter reads with its own credentials.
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
    A file in an operator's storage, as a listing describes it.

    A bucket's file is known by its key alone. A cloud drive's file also has the drive's own id, by which Smarter opens
    it, and the content type that the drive reports.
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
    A content delivery network in front of an operator's bucket, e.g. an AWS CloudFront distribution.

    Its download urls are signed with the operator's private key, which only the CDN's public key verifies. The
    private key is a :class:`~pydantic.SecretStr`, so that it never appears in a log or a repr.
    """

    model_config = ConfigDict(frozen=True)

    domain: str = Field(..., description="The CDN's domain, e.g. files.example.com.")
    key_pair_id: str = Field(..., description="The id of the CDN's public key, e.g. a CloudFront key's id.")
    private_key: SecretStr = Field(..., description="The PEM private key that signs the CDN's urls.")


class RemoteStorageService(InfrastructureService):
    """
    An operator's own object storage, which Smarter reads by assuming a role in the operator's account.

    :param provider_name: The name of the provider, e.g. ``aws``.
    """

    service_name = InfrastructureServiceNames.REMOTE_STORAGE
    error_class = RemoteStorageServiceError

    # --------------------------------------------------------------------------
    # primitives, which a provider implements
    # --------------------------------------------------------------------------
    @abstractmethod
    def _list_files(self, bucket: RemoteBucket, prefix: str, limit: int) -> list[RemoteFile]:
        """List the files whose keys start with ``prefix``, at most ``limit`` of them.

        Folders are not files.
        """

    @abstractmethod
    def _download_url(
        self, bucket: RemoteBucket, key: str, expires_in: int, filename: Optional[str], inline: bool
    ) -> str:
        """Return a url that downloads a file until it expires, shown in the browser if ``inline``."""

    @abstractmethod
    def _cdn_url(self, cdn: RemoteCdn, key: str, expires_in: int) -> str:
        """Return a url of a CDN that downloads a file until it expires, signed with the CDN's private key."""

    # --------------------------------------------------------------------------
    # operations
    # --------------------------------------------------------------------------
    def list_files(self, bucket: RemoteBucket, prefix: str = "", limit: int = MAX_REMOTE_FILES) -> list[RemoteFile]:
        """
        List the files of an operator's bucket whose keys start with a prefix.

        :param bucket: The bucket, and the role through which Smarter reads it.
        :param prefix: The start of the keys, e.g. ``slides/``, or empty for every file.
        :param limit: The most files to return, at most :data:`MAX_REMOTE_FILES`.
        :returns: The files, in the order of their keys.
        :raises RemoteStorageServiceError: If the role can't be assumed, or the bucket can't be listed.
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
        Return a url that downloads a file of an operator's bucket, without credentials, until it expires.

        The url is a credential: anyone who has it can download the file until it expires. It is never logged, and
        it is given only to the browser that a FileLibraryPlugin's link redirects.

        :param bucket: The bucket, and the role through which Smarter reads it.
        :param key: The file's key.
        :param expires_in: How many seconds the url works, at most :data:`MAX_DOWNLOAD_URL_SECONDS`.
        :param filename: The file name that the browser uses, or None for the key's.
        :param inline: Whether the browser shows the file, e.g. an image, rather than saving it.
        :returns: The url.
        :raises RemoteStorageServiceError: If ``expires_in`` is out of range, or the url can't be made.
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
        Return a url of a CDN in front of an operator's bucket that downloads a file until it expires.

        The url is signed locally, with the CDN's private key, so no request is made, and no role is assumed. Like a
        download url, it is a credential: it is never logged.

        :param cdn: The CDN, and the key that signs its urls.
        :param key: The file's key, which is its path on the CDN.
        :param expires_in: How many seconds the url works, at most :data:`MAX_DOWNLOAD_URL_SECONDS`.
        :returns: The url.
        :raises RemoteStorageServiceError: If ``expires_in`` is out of range, or the private key can't sign.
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
