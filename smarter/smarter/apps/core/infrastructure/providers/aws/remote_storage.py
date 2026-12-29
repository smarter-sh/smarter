"""
The files that another organization keeps in its own AWS account, and permits Smarter to read.

A university, for example, keeps its course slides in an S3 bucket, and wants its chatbot to find them. It should not
have to copy them to Smarter, or give Smarter a password. AWS has a mechanism for this. The university creates an IAM
role that may read the bucket, and declares that the platform's AWS account may *assume* the role. Smarter then asks AWS
for temporary credentials of that role whenever it needs the files.

:class:`S3RemoteStorageService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.remote_storage.RemoteStorageService` in this way.

**How it works**

1. The FileLibraryPlugin asks for the files of the bucket ``acme-training``, with the role
   ``arn:aws:iam::123456789012:role/smarter-file-library`` and an external id.
2. The service calls ``AssumeRole`` of AWS's Security Token Service (STS), and receives credentials that work for 15
   minutes. It keeps them until one minute before they expire, so that a busy plugin does not repeat the request.
3. It lists the bucket with these credentials.
4. When a person opens a file, the service signs a URL with the same credentials, and the person's browser downloads the
   file directly from S3.

**Rules**

- **The external id is required.** Smarter generates one for each plugin, and the organization's role demands it.
  Otherwise, another user of Smarter who learned the ARN of the role could create a plugin that reads the bucket. AWS
  calls this the "confused deputy" problem.
- **A URL can stop working before its lifetime ends**, because it is valid only as long as the credentials that signed
  it. This is why :data:`~smarter.apps.core.infrastructure.services.remote_storage.MAX_DOWNLOAD_URL_SECONDS` is 15
  minutes.
- **A bucket without a role is the platform's own**, and is read with the platform's own credentials.
- **A bucket behind CloudFront**, Amazon's content delivery network, is downloaded through CloudFront. The URL is then
  signed locally, with a private key that the organization gave to Smarter.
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
    from .provider import AWSProvider

ROLE_SESSION_NAME = "smarter-file-library"
"""The name of Smarter's sessions in the operator's role, which the operator sees in CloudTrail."""

ROLE_SESSION_SECONDS = MAX_DOWNLOAD_URL_SECONDS
"""How long the role's credentials last: 15 minutes, the least that AWS allows."""

CREDENTIALS_MARGIN = timedelta(minutes=1)
"""How long before they expire that the role's credentials are replaced."""


@dataclass
class AssumedRole:
    """
    Temporary permission to read one organization's bucket: an S3 client, and the time at which its credentials expire.

    :meth:`S3RemoteStorageService.client` creates one when it assumes the role of a bucket, and keeps it to use again.
    It is replaced one minute (:data:`CREDENTIALS_MARGIN`) before it expires.

    **Fields**

    - ``client``: a boto3 client of S3 that acts as the organization's role, and has no other permissions than that
      role.
    - ``expires_at``: the time at which AWS stops accepting its credentials, in UTC, 15 minutes after they were issued.
    """

    client: Any
    expires_at: datetime


class S3RemoteStorageService(RemoteStorageService):
    """
    Smarter's access to the S3 buckets of other organizations.

    Each bucket is read through a role in the AWS account of the organization that owns it, so the organization decides
    what Smarter can read, and can withdraw the permission at any time.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates one instance, which serves
    every FileLibraryPlugin that reads a bucket. The operations, such as :meth:`list_files` and :meth:`download_url`,
    are inherited. This class implements only the primitives that they call.

    It keeps the temporary credentials of each :class:`RemoteBucket` separately. Two plugins that read the same bucket
    with different external ids therefore never share them. A lock protects the credentials, because several requests
    can use the service at the same time.

    :param provider: The AWS provider, whose credentials are used to assume the roles.
    :param sts_client: The boto3 client of STS, e.g. a stub in a test, or None to create one from the provider's
        session. A service with a given client is always ready.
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
        """
        Whether AWS accepts the platform's credentials, or an STS client already exists.

        Whether an organization's role trusts the platform is known only when its bucket is read.
        """
        if self._sts_client is not None:
            return True
        return self.provider.ready

    @property
    def sts_client(self) -> Any:
        """
        The boto3 client of AWS's Security Token Service, created when it is first used.

        :raises RemoteStorageServiceError: If AWS is not configured.
        """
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
        Create an S3 client with the temporary credentials of a role.

        :param credentials: The ``Credentials`` of an ``AssumeRole`` response.
        :param region: The region of the bucket.
        :returns: The client, which signs with Signature Version 4.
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
        Return an S3 client with the platform's own credentials, for a bucket of the platform.

        :param region: The region of the bucket, or None for that of the platform's session.
        :returns: The client, which signs with Signature Version 4. One is created for each region, and kept.
        :raises RemoteStorageServiceError: If AWS is not configured.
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
        Return an S3 client that may read a bucket, and assume the bucket's role if necessary.

        :param bucket: The bucket. If it has no role, the client has the platform's own credentials.
        :returns: The client. Its credentials remain valid for at least one more minute.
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
        """
        Return the files of a bucket whose keys begin with a prefix.

        A key that ends with a slash is omitted. It is an empty object that the S3 console creates to represent a
        folder.

        :param bucket: The bucket.
        :param prefix: The prefix, or empty for every file.
        :param limit: The maximum number of files.
        :returns: The files, ordered by key.
        """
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
        """
        Return a URL that downloads a file directly from S3.

        :param bucket: The bucket.
        :param key: The key of the file. S3 is not asked whether it exists.
        :param expires_in: The lifetime of the URL, in seconds. The URL can stop working earlier, when the role's
            credentials expire.
        :param filename: The name under which the browser saves the file, or None to let the browser decide. Double
            quotes are removed from it.
        :param inline: True to let the browser show the file instead of saving it. It has no effect without a
            ``filename``.
        :returns: The URL.
        """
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
        """
        Return a CloudFront URL of a file, signed with the organization's private key.

        The signature is computed locally, as RSA with SHA-1, which CloudFront requires. CloudFront verifies it with the
        public key that the organization registered.

        :param cdn: The CloudFront distribution, and the key pair.
        :param key: The key of the file.
        :param expires_in: The lifetime of the URL, in seconds.
        :returns: The URL.
        :raises RemoteStorageServiceError: If the private key is not an RSA key.
        """
        pem = cdn.private_key.get_secret_value().encode("utf-8")
        private_key = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise self.error_class(f"The private key of CDN {cdn.domain} is not an RSA key, which CloudFront requires.")

        def rsa_signer(message: bytes) -> bytes:
            """
            Sign the policy of a CloudFront URL.

            :param message: The policy.
            :returns: The signature.
            """
            # CloudFront verifies a signed url's signature as RSA with SHA-1, and PKCS #1 v1.5 padding.
            return private_key.sign(message, padding.PKCS1v15(), hashes.SHA1())  # nosec B303

        signer = CloudFrontSigner(cdn.key_pair_id, rsa_signer)
        url = f"https://{cdn.domain}/{quote(key)}"
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        signed_url = signer.generate_presigned_url(url, date_less_than=expires_at)
        return str(signed_url)


__all__ = ["AssumedRole", "S3RemoteStorageService"]
