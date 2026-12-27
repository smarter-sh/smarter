"""
Private file storage on AWS: the S3 bucket in which the platform keeps files that are not public.

The bucket, ``smarter_settings.aws_s3_exports_bucket_name``, belongs to one environment of the platform. It contains,
for example, the archives of users' data exports, the files of FileStores, and the backups of the Databases that App
Builder makes. The Terraform code of the ``smarter-infrastructure`` repository creates the bucket. It blocks all public
access, encrypts the objects, and deletes some of them automatically: data exports after one day, and App Builder's
backups and deleted files after 30 days. All other files remain until the platform deletes them.

:class:`S3StorageService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.storage.StorageService`, which contains the operations and an
example.

**Why each presigned URL is signed with new credentials**

A presigned URL stops working when the credentials that signed it expire, even if its own lifetime is longer. In a pod,
the credentials are those of an IAM role, and last an hour. The AWS SDK replaces them only when about 15 minutes remain,
so a URL that is meant to work for an hour could stop after a quarter of one. :meth:`S3StorageService.signing_client`
therefore obtains new credentials for each URL (issue #1102).

URLs are signed with Signature Version 4, which AWS requires for a lifetime of more than an hour.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import boto3
from botocore.config import Config
from botocore.credentials import RefreshableCredentials

from smarter.common.conf import smarter_settings

from ...services.storage import StorageObject, StorageService

if TYPE_CHECKING:
    from .provider import AWSProvider


class S3StorageService(StorageService):
    """
    The private S3 bucket of one environment of the platform, e.g. ``exports.alpha.platform.example.com``.

    Nobody can open its files directly. The platform reads and writes them with its own credentials, and gives a person
    access to one file with a presigned URL. The public files of the web console are in another bucket, which this class
    does not use.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates the service. The operations,
    such as :meth:`put_object` and :meth:`presigned_url`, are inherited. This class implements only the primitives that
    they call. Every object that it writes is encrypted with a key that S3 manages (AES-256).

    :param provider: The AWS provider, whose credentials are used.
    :param bucket: The name of the bucket, or None for ``smarter_settings.aws_s3_exports_bucket_name``.
    :param client: The boto3 client of S3, e.g. a stub in a test, or None to create one from the provider's session. A
        service with a given client is always ready, and also signs URLs with it.
    """

    def __init__(
        self,
        provider: "AWSProvider",
        bucket: Optional[str] = None,
        client: Optional[Any] = None,
        **kwargs,
    ):
        super().__init__(provider.provider_name, **kwargs)
        self.provider = provider
        self._bucket = bucket
        self._client = client
        self._client_was_given = client is not None

    @property
    def ready(self) -> bool:
        """
        Whether AWS accepts the platform's credentials, or a client already exists.

        The permissions for the bucket are not verified.
        """
        if self._client is not None:
            return True
        return self.provider.ready

    @property
    def bucket(self) -> str:
        """
        The name of the private bucket.

        It is ``smarter_settings.aws_s3_exports_bucket_name``, unless the constructor received another.
        """
        if self._bucket:
            return self._bucket
        return smarter_settings.aws_s3_exports_bucket_name

    @property
    def client(self) -> Any:
        """
        The boto3 client of S3, created from the provider's session when it is first used.

        :raises StorageServiceError: If AWS is not configured.
        :raises InfrastructureConfigurationError: In the unit tests, unless the provider permits it.
        """
        if self._client is None:
            self.provider.require_live()
            session = self.provider.session
            if session is None:
                raise self.error_class("AWS is not configured, so there is no S3 client.")
            self._client = self.client_of(session)
            self.connection_state(True)
        return self._client

    @staticmethod
    def client_of(session: boto3.Session) -> Any:
        """
        Create an S3 client that signs with Signature Version 4.

        :param session: The boto3 session whose credentials the client uses.
        :returns: The client, for the region ``smarter_settings.aws_region``.
        """
        config = Config(signature_version="s3v4")
        return session.client("s3", region_name=smarter_settings.aws_region, config=config)

    def signing_client(self) -> Any:
        """
        Return a client that can sign a presigned URL for its whole lifetime.

        If the platform's credentials are temporary, such as those of a pod's IAM role, a new session is created, so
        that the credentials have just been issued. Permanent credentials, and a client that the constructor received,
        do not need this, and the service's own client is returned.

        :returns: The client.
        """
        client = self.client
        if self._client_was_given:
            return client
        session = self.provider.session
        if session is None:
            return client
        credentials = session.get_credentials()
        if not isinstance(credentials, RefreshableCredentials):
            return client
        profile_name = self.provider.base.aws_profile or None
        fresh_session = boto3.Session(region_name=session.region_name, profile_name=profile_name)
        return self.client_of(fresh_session)

    def _put_object(self, key: str, content: bytes, content_type: str) -> None:
        """
        Save an object, encrypted, and replace any that has the same key.

        :param key: The key.
        :param content: The contents.
        :param content_type: The MIME type.
        """
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )

    def _presigned_url(self, key: str, expires_in: int, filename: Optional[str]) -> str:
        """
        Return a URL that downloads an object until it expires.

        The URL is computed locally. S3 is not asked whether the object exists.

        :param key: The key.
        :param expires_in: The lifetime of the URL, in seconds.
        :param filename: The name under which the browser saves the file, or None to let the browser decide. Double
            quotes are removed from it.
        :returns: The URL.
        """
        params = {"Bucket": self.bucket, "Key": key}
        if filename:
            # A double quote would end the header's quoted file name early, so it is left out.
            safe_filename = filename.replace('"', "")
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_filename}"'
        client = self.signing_client()
        url = client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)
        return str(url)

    def _get_object(self, key: str) -> bytes:
        """
        Return the contents of an object.

        The whole object is read into memory.

        :param key: The key.
        :returns: The contents.
        """
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        content = response["Body"].read()
        return bytes(content)

    def _delete_object(self, key: str) -> None:
        """
        Delete an object.

        Deleting one that does not exist is not an error.

        :param key: The key.
        """
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def _put_file(self, key: str, path: Path, content_type: str) -> None:
        """
        Save a file as an object, encrypted.

        A large file is sent in parts, and never read into memory as a whole.

        :param key: The key.
        :param path: The path of the file.
        :param content_type: The MIME type.
        """
        # upload_file() sends a large file in parts.
        options = {"ContentType": content_type, "ServerSideEncryption": "AES256"}
        self.client.upload_file(str(path), self.bucket, key, ExtraArgs=options)

    def _list_objects(self, prefix: str) -> Iterator[StorageObject]:
        """
        Yield the objects whose keys begin with a prefix.

        S3 returns them in pages of a thousand.

        :param prefix: The prefix.
        :returns: The objects, ordered by key.
        """
        # S3 lists a thousand objects at a time.
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
        for page in pages:
            for item in page.get("Contents", []):
                yield StorageObject(key=item["Key"], size=item["Size"], last_modified=item["LastModified"])

    def _copy_object(self, key: str, new_key: str) -> None:
        """
        Copy an object to another key of the bucket, within S3 and without downloading it.

        :param key: The key of the object.
        :param new_key: The key of the copy.
        """
        source = {"Bucket": self.bucket, "Key": key}
        self.client.copy_object(CopySource=source, Bucket=self.bucket, Key=new_key, ServerSideEncryption="AES256")


__all__ = ["S3StorageService"]
