"""
The storage service of AWS: the environment's private S3 bucket of exports.

:class:`S3StorageService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.storage.StorageService` with an S3 client of the AWS
provider's boto3 session. Its bucket, ``smarter_settings.aws_s3_exports_bucket_name``, is created by
smarter-infrastructure: it blocks all public access, encrypts its objects, and deletes them after a
day. A presigned url is signed with Signature Version 4, which AWS requires for urls that last
longer than an hour.

A presigned url stops working when the credentials that signed it expire, whatever its expiry says. In
a pod those are its IAM role's temporary credentials (IRSA), which last an hour, and which botocore
refreshes only when about 15 minutes remain: signed with them, a url could stop working after a quarter
of an hour. So a url is signed with credentials fetched for it (:meth:`S3StorageService.signing_client`),
which have their whole lifetime left (issue #1102).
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
    AWS S3, as the platform's private object storage.

    :param provider: The AWS provider, which authenticates with AWS.
    :param bucket: The bucket, by default ``smarter_settings.aws_s3_exports_bucket_name``.
    :param client: An S3 client, e.g. one that a test stubs, or None for one of the provider's session.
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
        """Whether the AWS provider is ready, i.e. authenticated with AWS."""
        if self._client is not None:
            return True
        return self.provider.ready

    @property
    def bucket(self) -> str:
        """The private bucket, ``smarter_settings.aws_s3_exports_bucket_name`` unless one was given."""
        if self._bucket:
            return self._bucket
        return smarter_settings.aws_s3_exports_bucket_name

    @property
    def client(self) -> Any:
        """The S3 client, created from the provider's boto3 session when it is first used."""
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
        Return an S3 client of a boto3 session, which signs with Signature Version 4.

        :param session: The session.
        :returns: The client.
        """
        config = Config(signature_version="s3v4")
        return session.client("s3", region_name=smarter_settings.aws_region, config=config)

    def signing_client(self) -> Any:
        """
        Return the S3 client that signs a presigned url: one whose credentials have their whole lifetime left.

        Temporary credentials, e.g. an IAM role's in a pod, are fetched again, with a new session, so that
        a url signed for an hour works for the hour. Credentials that don't expire, e.g. an access key
        pair, and a client that was given, sign with the service's own client.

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
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )

    def _presigned_url(self, key: str, expires_in: int, filename: Optional[str]) -> str:
        params = {"Bucket": self.bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        client = self.signing_client()
        url = client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)
        return str(url)

    def _get_object(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        content = response["Body"].read()
        return bytes(content)

    def _delete_object(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def _put_file(self, key: str, path: Path, content_type: str) -> None:
        # upload_file() sends a large file in parts.
        options = {"ContentType": content_type, "ServerSideEncryption": "AES256"}
        self.client.upload_file(str(path), self.bucket, key, ExtraArgs=options)

    def _list_objects(self, prefix: str) -> Iterator[StorageObject]:
        # S3 lists a thousand objects at a time.
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
        for page in pages:
            for item in page.get("Contents", []):
                yield StorageObject(key=item["Key"], size=item["Size"], last_modified=item["LastModified"])

    def _copy_object(self, key: str, new_key: str) -> None:
        source = {"Bucket": self.bucket, "Key": key}
        self.client.copy_object(CopySource=source, Bucket=self.bucket, Key=new_key, ServerSideEncryption="AES256")


__all__ = ["S3StorageService"]
