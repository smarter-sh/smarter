"""
The remote storage service of AWS: an operator's own S3 bucket, read through a role in the operator's account.

:class:`S3RemoteStorageService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.remote_storage.RemoteStorageService`. For each bucket it asks AWS STS
for the temporary credentials of the operator's role (``AssumeRole``), passing the external id that Smarter generated
for the plugin, which the role's trust policy requires. That keeps another Smarter user who learns the role's ARN from
reading the bucket with it: the "confused deputy" problem, which AWS's external id exists to solve.

The role's credentials last 15 minutes, the least that AWS allows, and are kept until a minute before they expire, so
that a busy plugin assumes its role about once every 14 minutes rather than on every call. A download url is signed
with them, so it works only while they do: :data:`MAX_DOWNLOAD_URL_SECONDS` is 15 minutes for that reason.

A bucket without a role is the platform's own, read with the platform's own credentials, which its pods' IAM role
already gives it.

A bucket behind a CloudFront distribution is downloaded through the distribution instead, with a url that the
operator's private key signs, locally: CloudFront checks the signature with the public key that the operator gave it.
"""

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.signers import CloudFrontSigner
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from smarter.apps.core.infrastructure.services.remote_storage import (
    MAX_DOWNLOAD_URL_SECONDS,
    RemoteBucket,
    RemoteCdn,
    RemoteFile,
    RemoteStorageService,
)

if TYPE_CHECKING:
    from smarter.apps.core.infrastructure.providers.aws.provider import AWSProvider

ROLE_SESSION_NAME = "smarter-file-library"
"""The name of Smarter's sessions in the operator's role, which the operator sees in CloudTrail."""

ROLE_SESSION_SECONDS = MAX_DOWNLOAD_URL_SECONDS
"""How long the role's credentials last: 15 minutes, the least that AWS allows."""

CREDENTIALS_MARGIN = timedelta(minutes=1)
"""How long before they expire that the role's credentials are replaced."""


@dataclass
class AssumedRole:
    """An S3 client with the temporary credentials of an operator's role, and when they expire."""

    client: Any
    expires_at: datetime


class S3RemoteStorageService(RemoteStorageService):
    """
    AWS S3 buckets in operators' own accounts, read through roles that trust the platform's own role.

    :param provider: The AWS provider, whose credentials assume the operators' roles.
    :param sts_client: An STS client, e.g. one that a test stubs, or None for one of the provider's session.
    """

    def __init__(self, provider: "AWSProvider", sts_client: Optional[Any] = None, **kwargs):
        super().__init__(provider.provider_name, **kwargs)
        self.provider = provider
        self._sts_client = sts_client
        self._roles: dict[RemoteBucket, AssumedRole] = {}
        self._roles_lock = threading.Lock()
        self._own_clients: dict[Optional[str], Any] = {}

    @property
    def ready(self) -> bool:
        """Whether the AWS provider is ready, i.e. authenticated with AWS."""
        if self._sts_client is not None:
            return True
        return self.provider.ready

    @property
    def sts_client(self) -> Any:
        """The STS client of the provider's session, created when it is first used."""
        if self._sts_client is None:
            session = self.provider.session
            if session is None:
                raise self.error_class("AWS is not configured, so no role can be assumed.")
            self._sts_client = session.client("sts")
            self.connection_state(True)
        return self._sts_client

    @staticmethod
    def s3_client_of(credentials: dict[str, Any], region: Optional[str]) -> Any:
        """
        Return an S3 client with a role's temporary credentials, which signs with Signature Version 4.

        :param credentials: The ``Credentials`` of an ``AssumeRole`` response.
        :param region: The bucket's region.
        :returns: The client.
        """
        session = boto3.Session(
            aws_access_key_id=credentials["AccessKeyId"],
            aws_secret_access_key=credentials["SecretAccessKey"],
            aws_session_token=credentials["SessionToken"],
            region_name=region,
        )
        config = Config(signature_version="s3v4")
        return session.client("s3", region_name=region, config=config)

    def own_client(self, region: Optional[str]) -> Any:
        """
        Return an S3 client with the platform's own credentials, for its own bucket, which signs with Signature Version 4.

        :param region: The bucket's region, or None for the region of the platform's AWS session.
        :returns: The client, made once per region.
        """
        with self._roles_lock:
            client = self._own_clients.get(region)
            if client is not None:
                return client
            session = self.provider.session
            if session is None:
                raise self.error_class("AWS is not configured, so the platform's bucket can't be read.")
            config = Config(signature_version="s3v4")
            client = session.client("s3", region_name=region, config=config)
            self._own_clients[region] = client
            return client

    def client(self, bucket: RemoteBucket) -> Any:
        """
        Return an S3 client with the credentials of the bucket's role, assuming the role when they are near expiry.

        A bucket without a role is the platform's own: its client has the platform's own credentials.

        :param bucket: The bucket, and its role.
        :returns: The client.
        """
        if bucket.role_arn is None:
            return self.own_client(bucket.region)
        now = datetime.now(timezone.utc)
        with self._roles_lock:
            assumed = self._roles.get(bucket)
            if assumed is not None and assumed.expires_at - CREDENTIALS_MARGIN > now:
                return assumed.client
            response = self.sts_client.assume_role(
                RoleArn=bucket.role_arn,
                RoleSessionName=ROLE_SESSION_NAME,
                ExternalId=bucket.external_id,
                DurationSeconds=ROLE_SESSION_SECONDS,
            )
            credentials = response["Credentials"]
            client = self.s3_client_of(credentials, bucket.region)
            expires_at = credentials["Expiration"]
            self._roles[bucket] = AssumedRole(client=client, expires_at=expires_at)
            return client

    def _list_files(self, bucket: RemoteBucket, prefix: str, limit: int) -> list[RemoteFile]:
        client = self.client(bucket)
        paginator = client.get_paginator("list_objects_v2")
        pages = paginator.paginate(Bucket=bucket.name, Prefix=prefix)
        files: list[RemoteFile] = []
        for page in pages:
            for item in page.get("Contents", []):
                key = item["Key"]
                # A key that ends with a slash is a folder that the S3 console made, not a file.
                if key.endswith("/"):
                    continue
                remote_file = RemoteFile(key=key, size=item["Size"], last_modified=item["LastModified"])
                files.append(remote_file)
                if len(files) >= limit:
                    return files
        return files

    def _download_url(
        self, bucket: RemoteBucket, key: str, expires_in: int, filename: Optional[str], inline: bool
    ) -> str:
        params = {"Bucket": bucket.name, "Key": key}
        if filename:
            disposition = "inline" if inline else "attachment"
            # A double quote would end the header's quoted file name early, so it is left out.
            safe_filename = filename.replace('"', "")
            params["ResponseContentDisposition"] = f'{disposition}; filename="{safe_filename}"'
        client = self.client(bucket)
        url = client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)
        return str(url)

    def _cdn_url(self, cdn: RemoteCdn, key: str, expires_in: int) -> str:
        pem = cdn.private_key.get_secret_value().encode("utf-8")
        private_key = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise self.error_class(f"The private key of CDN {cdn.domain} is not an RSA key, which CloudFront requires.")

        def rsa_signer(message: bytes) -> bytes:
            # CloudFront verifies a signed url's signature as RSA with SHA-1, and PKCS #1 v1.5 padding.
            return private_key.sign(message, padding.PKCS1v15(), hashes.SHA1())  # nosec B303

        signer = CloudFrontSigner(cdn.key_pair_id, rsa_signer)
        url = f"https://{cdn.domain}/{quote(key)}"
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        signed_url = signer.generate_presigned_url(url, date_less_than=expires_at)
        return str(signed_url)


__all__ = ["AssumedRole", "S3RemoteStorageService"]
