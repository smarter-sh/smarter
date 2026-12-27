"""
Test how the platform reads files from an operator's storage, in memory and in AWS S3.

The tests cover :mod:`smarter.apps.core.infrastructure.services.remote_storage` with the in-memory provider, and
:class:`~smarter.apps.core.infrastructure.providers.aws.remote_storage.S3RemoteStorageService`. The STS and S3 clients
are real boto3 clients with fake credentials, and botocore's ``Stubber`` supplies their responses, so nothing reaches
AWS. A download URL is computed locally, without a request.
"""

import base64
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, PropertyMock, patch
from urllib.parse import parse_qs, urlparse

import boto3
from botocore.config import Config
from botocore.signers import CloudFrontSigner
from botocore.stub import Stubber
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from pydantic import SecretStr

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    RemoteStorageServiceError,
)
from smarter.apps.core.infrastructure.providers.aws import AWSProvider
from smarter.apps.core.infrastructure.providers.aws.remote_storage import (
    ROLE_SESSION_NAME,
    ROLE_SESSION_SECONDS,
    S3RemoteStorageService,
)
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.remote_storage import (
    MAX_DOWNLOAD_URL_SECONDS,
    RemoteBucket,
    RemoteCdn,
)
from smarter.apps.core.infrastructure.signals import infrastructure_operation_failed

from .base import InfrastructureTestBase

BUCKET = RemoteBucket(
    name="files.example.com",
    region="us-east-1",
    role_arn="arn:aws:iam::000000000000:role/smarter-file-library",
    external_id="smarter-external-id",
)
OTHER_ROLE = RemoteBucket(
    name=BUCKET.name,
    region=BUCKET.region,
    role_arn=BUCKET.role_arn,
    external_id="someone-elses-external-id",
)
PLATFORM_BUCKET = RemoteBucket(name="platform.example.com", region="us-east-2")
"""The platform's own bucket, which has no role: Smarter reads it with its own credentials."""
KEY = "slides/week-1.pdf"


def private_key_pem(private_key) -> str:
    """
    Return a private key as PEM text, as an operator would store it in a Secret.

    :param private_key: The key, from the ``cryptography`` package.
    :returns: The unencrypted key, in PKCS #8 format.
    """
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


def cloudfront_base64_decode(value: str) -> bytes:
    """
    Decode the signature of a CloudFront signed URL.

    CloudFront replaces three characters of base64, so that the result is safe in a URL: ``+`` with ``-``, ``=`` with
    ``_`` and ``/`` with ``~``. This function restores them before it decodes the value.

    :param value: The URL's ``Signature`` parameter.
    :returns: The signature.
    """
    standard = value.replace("-", "+").replace("_", "=").replace("~", "/")
    return base64.b64decode(standard)


def fake_client(service: str):
    """
    Return a real boto3 client with fake credentials, for botocore's ``Stubber``.

    :param service: The name of the AWS service, e.g. ``s3``.
    :returns: The client.
    """
    return boto3.client(
        service,
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
        aws_session_token="testing",
        config=Config(signature_version="s3v4"),
    )


def assume_role_response(expires_in: timedelta = timedelta(minutes=15)) -> dict:
    """
    Return the response of STS to a request to assume a role.

    :param expires_in: The time until the credentials in the response expire.
    :returns: The response.
    """
    expiration = datetime.now(timezone.utc) + expires_in
    return {
        "Credentials": {
            "AccessKeyId": "ASIATESTING000000000",
            "SecretAccessKey": "testing",
            "SessionToken": "testing",
            "Expiration": expiration,
        },
        "AssumedRoleUser": {
            "AssumedRoleId": "AROATESTING000000000:smarter-file-library",
            "Arn": "arn:aws:sts::000000000000:assumed-role/smarter-file-library/smarter-file-library",
        },
    }


def assume_role_params() -> dict:
    """
    Return the parameters that STS must receive when the platform assumes the role of :data:`BUCKET`.

    :returns: The parameters.
    """
    return {
        "RoleArn": BUCKET.role_arn,
        "RoleSessionName": ROLE_SESSION_NAME,
        "ExternalId": BUCKET.external_id,
        "DurationSeconds": ROLE_SESSION_SECONDS,
    }


class TestInMemoryRemoteStorageService(InfrastructureTestBase):
    """
    Test the operations with which the platform reads files that an operator keeps in their own storage.

    The operator allows this with a role that requires an external id, so the platform can list the files and give a
    person a link to one. A link works for 15 minutes at most, and can also lead to the operator's CDN. The platform's
    own bucket needs no role. The tests use the in-memory provider's service: they add files with ``add_file()``,
    examine ``assumed_roles``, and simulate an error with ``fail``.
    """

    def setUp(self):
        super().setUp()
        self.remote_storage = self.provider.remote_storage

    def test_facade(self):
        """``infrastructure.remote_storage`` is the provider's remote storage."""
        self.assertIs(infrastructure.remote_storage, self.remote_storage)
        self.assertEqual(self.remote_storage.service_name, InfrastructureServiceNames.REMOTE_STORAGE)
        self.assertEqual(str(self.remote_storage), "memory.remote_storage")

    def test_list_files(self):
        """Files are listed by prefix, sorted by key, up to the limit, through the bucket's role."""
        self.remote_storage.add_file(BUCKET, "slides/week-2.pdf")
        self.remote_storage.add_file(BUCKET, KEY, size=2048)
        self.remote_storage.add_file(BUCKET, "images/logo.png")

        files = self.remote_storage.list_files(BUCKET, prefix="slides/")
        keys = [remote_file.key for remote_file in files]
        self.assertEqual(keys, [KEY, "slides/week-2.pdf"])
        self.assertEqual(files[0].size, 2048)

        everything = self.remote_storage.list_files(BUCKET)
        self.assertEqual(len(everything), 3)
        first = self.remote_storage.list_files(BUCKET, limit=1)
        self.assertEqual([remote_file.key for remote_file in first], ["images/logo.png"])
        self.assertEqual(self.remote_storage.assumed_roles[0], (BUCKET.role_arn, BUCKET.external_id))

    def test_platform_bucket_assumes_no_role(self):
        """The platform's own bucket is read without assuming a role."""
        self.remote_storage.add_file(PLATFORM_BUCKET, "stackademy/syllabi/CS101.pdf")
        files = self.remote_storage.list_files(PLATFORM_BUCKET, prefix="stackademy/")
        self.assertEqual([remote_file.key for remote_file in files], ["stackademy/syllabi/CS101.pdf"])
        self.assertEqual(self.remote_storage.assumed_roles, [])

    def test_another_external_id_is_refused(self):
        """A role cannot be assumed with an external id other than its own."""
        self.remote_storage.add_file(BUCKET, KEY)
        with self.assertRaises(RemoteStorageServiceError):
            self.remote_storage.list_files(OTHER_ROLE)

    def test_download_url(self):
        """A download URL contains its expiry, the file's name, and whether the browser displays the file."""
        self.remote_storage.add_file(BUCKET, KEY)
        url = self.remote_storage.download_url(BUCKET, KEY, expires_in=300, filename="week-1.pdf")
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["expires_in"], ["300"])
        self.assertEqual(query["disposition"], ["inline"])
        self.assertEqual(query["filename"], ["week-1.pdf"])

        attachment = self.remote_storage.download_url(BUCKET, KEY, expires_in=60, inline=False)
        self.assertIn("disposition=attachment", attachment)
        self.assertNotIn("filename", attachment)

    def test_expiry_out_of_range(self):
        """A URL that would last less than one second or more than 15 minutes is refused."""
        cdn = RemoteCdn(domain="cdn.example.com", key_pair_id="K2TESTING", private_key=SecretStr("not a key"))
        for expires_in in (0, MAX_DOWNLOAD_URL_SECONDS + 1):
            with self.assertRaises(RemoteStorageServiceError):
                self.remote_storage.download_url(BUCKET, KEY, expires_in=expires_in)
            with self.assertRaises(RemoteStorageServiceError):
                self.remote_storage.cdn_url(cdn, KEY, expires_in=expires_in)

    def test_cdn_url(self):
        """A CDN URL contains the file's path and the key pair's id, and the CDN's ``repr()`` hides its private key."""
        cdn = RemoteCdn(domain="cdn.example.com", key_pair_id="K2TESTING", private_key=SecretStr("the private key"))
        url = self.remote_storage.cdn_url(cdn, KEY, expires_in=300)
        parsed = urlparse(url)
        self.assertEqual(parsed.netloc, "cdn.example.com")
        self.assertEqual(parsed.path, f"/{KEY}")
        self.assertEqual(parse_qs(parsed.query)["key_pair_id"], ["K2TESTING"])
        self.assertNotIn("the private key", repr(cdn))

    def test_not_ready(self):
        """Nothing is listed while the provider is not ready."""
        self.provider.ready = False
        with self.assertRaises(InfrastructureNotReadyError):
            self.remote_storage.list_files(BUCKET)

    def test_failures_are_translated(self):
        """An error is raised as RemoteStorageServiceError, and sends the failure signal."""
        events = self.capture(infrastructure_operation_failed)
        self.remote_storage.fail = "the role is gone"
        cdn = RemoteCdn(domain="cdn.example.com", key_pair_id="K2TESTING", private_key=SecretStr("the private key"))
        for call in (
            lambda: self.remote_storage.list_files(BUCKET),
            lambda: self.remote_storage.download_url(BUCKET, KEY, expires_in=60),
            lambda: self.remote_storage.cdn_url(cdn, KEY, expires_in=60),
        ):
            with self.assertRaises(RemoteStorageServiceError):
                call()
        operations = [event["operation"] for event in self.sent(events, infrastructure_operation_failed)]
        self.assertEqual(operations, ["list_files", "download_url", "cdn_url"])


class TestS3RemoteStorageService(InfrastructureTestBase):
    """
    Test the requests with which the platform reads an operator's S3 bucket.

    The platform assumes the operator's role with STS, and reuses the temporary credentials until they are about to
    expire. Its own bucket is read with its own AWS session. A CloudFront URL is signed with the operator's private key.
    ``setUp()`` creates the service with a stubbed STS client, and patches ``s3_client_of()`` so that a role's S3 client
    is also a stub. The stubs check the parameters of each request.
    """

    def setUp(self):
        super().setUp()
        self.sts = fake_client("sts")
        self.sts_stubber = Stubber(self.sts)
        self.sts_stubber.activate()
        self.addCleanup(self.sts_stubber.deactivate)
        self.s3 = fake_client("s3")
        self.s3_stubber = Stubber(self.s3)
        self.s3_stubber.activate()
        self.addCleanup(self.s3_stubber.deactivate)
        self.remote_storage = S3RemoteStorageService(AWSProvider(), sts_client=self.sts)
        self.s3_client_of_patcher = patch.object(S3RemoteStorageService, "s3_client_of", return_value=self.s3)
        self.s3_client_of = self.s3_client_of_patcher.start()
        self.addCleanup(self.s3_client_of_patcher.stop)

    def test_list_files(self):
        """The role is assumed with the external id, and the bucket's files are listed without its folders."""
        self.sts_stubber.add_response("assume_role", assume_role_response(), assume_role_params())
        last_modified = datetime(2026, 3, 1, tzinfo=timezone.utc)
        contents = [
            {"Key": "slides/", "Size": 0, "LastModified": last_modified},
            {"Key": KEY, "Size": 2048, "LastModified": last_modified},
            {"Key": "slides/week-2.pdf", "Size": 4096, "LastModified": last_modified},
        ]
        self.s3_stubber.add_response(
            "list_objects_v2",
            {"Contents": contents, "IsTruncated": False},
            {"Bucket": BUCKET.name, "Prefix": "slides/"},
        )
        files = self.remote_storage.list_files(BUCKET, prefix="slides/")
        self.assertEqual([remote_file.key for remote_file in files], [KEY, "slides/week-2.pdf"])
        self.assertEqual(files[0].size, 2048)
        self.assertEqual(files[0].last_modified, last_modified)
        self.sts_stubber.assert_no_pending_responses()
        self.s3_stubber.assert_no_pending_responses()
        credentials, region = self.s3_client_of.call_args.args
        self.assertEqual(credentials["AccessKeyId"], "ASIATESTING000000000")
        self.assertEqual(region, BUCKET.region)

    def test_list_files_stops_at_the_limit(self):
        """A listing ends when it reaches the limit, without requesting the next page."""
        self.sts_stubber.add_response("assume_role", assume_role_response(), assume_role_params())
        last_modified = datetime(2026, 3, 1, tzinfo=timezone.utc)
        contents = [
            {"Key": "a.pdf", "Size": 1, "LastModified": last_modified},
            {"Key": "b.pdf", "Size": 1, "LastModified": last_modified},
        ]
        self.s3_stubber.add_response(
            "list_objects_v2",
            {"Contents": contents, "IsTruncated": True, "NextContinuationToken": "next"},
            {"Bucket": BUCKET.name, "Prefix": ""},
        )
        files = self.remote_storage.list_files(BUCKET, limit=1)
        self.assertEqual([remote_file.key for remote_file in files], ["a.pdf"])

    def test_credentials_are_reused_until_near_expiry(self):
        """A role's credentials are reused, and requested again when they are about to expire."""
        self.sts_stubber.add_response("assume_role", assume_role_response(), assume_role_params())
        self.remote_storage.download_url(BUCKET, KEY, expires_in=60)
        self.remote_storage.download_url(BUCKET, KEY, expires_in=60)
        self.sts_stubber.assert_no_pending_responses()
        self.assertEqual(self.s3_client_of.call_count, 1)

        expiring = S3RemoteStorageService(AWSProvider(), sts_client=self.sts)
        soon = assume_role_response(expires_in=timedelta(seconds=30))
        self.sts_stubber.add_response("assume_role", soon, assume_role_params())
        self.sts_stubber.add_response("assume_role", assume_role_response(), assume_role_params())
        expiring.download_url(BUCKET, KEY, expires_in=60)
        expiring.download_url(BUCKET, KEY, expires_in=60)
        self.sts_stubber.assert_no_pending_responses()

    def test_platform_bucket_uses_the_platform_credentials(self):
        """The platform's own bucket is read with a client of its own session, created once, without STS."""
        session = MagicMock()
        session.client.return_value = self.s3
        last_modified = datetime(2026, 3, 1, tzinfo=timezone.utc)
        contents = [{"Key": "stackademy/syllabi/CS101.pdf", "Size": 10, "LastModified": last_modified}]
        for _ in range(2):
            self.s3_stubber.add_response(
                "list_objects_v2",
                {"Contents": contents, "IsTruncated": False},
                {"Bucket": PLATFORM_BUCKET.name, "Prefix": "stackademy/"},
            )
        with patch.object(AWSProvider, "session", new_callable=PropertyMock, return_value=session):
            first = self.remote_storage.list_files(PLATFORM_BUCKET, prefix="stackademy/")
            second = self.remote_storage.list_files(PLATFORM_BUCKET, prefix="stackademy/")
        self.assertEqual([remote_file.key for remote_file in first], ["stackademy/syllabi/CS101.pdf"])
        self.assertEqual(first, second)
        self.s3_stubber.assert_no_pending_responses()
        # the stubbed STS client has no responses, so assuming a role would have raised.
        self.s3_client_of.assert_not_called()
        session.client.assert_called_once()
        self.assertEqual(session.client.call_args.args, ("s3",))
        self.assertEqual(session.client.call_args.kwargs["region_name"], PLATFORM_BUCKET.region)

    def test_platform_bucket_in_the_session_region(self):
        """A platform bucket without a region is read in the region of the AWS session."""
        session = MagicMock()
        session.client.return_value = self.s3
        bucket = RemoteBucket(name=PLATFORM_BUCKET.name, region=None)
        self.s3_stubber.add_response(
            "list_objects_v2", {"Contents": [], "IsTruncated": False}, {"Bucket": bucket.name, "Prefix": ""}
        )
        with patch.object(AWSProvider, "session", new_callable=PropertyMock, return_value=session):
            self.assertEqual(self.remote_storage.list_files(bucket), [])
        self.assertIsNone(session.client.call_args.kwargs["region_name"])

    def test_platform_bucket_without_a_session(self):
        """Without an AWS session, the platform's own bucket cannot be read."""
        with patch.object(AWSProvider, "session", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(RemoteStorageServiceError):
                self.remote_storage.list_files(PLATFORM_BUCKET)

    def test_download_url(self):
        """A download URL has a Signature Version 4 and an expiry, and is displayed in the browser by default."""
        self.sts_stubber.add_response("assume_role", assume_role_response(), assume_role_params())
        url = self.remote_storage.download_url(BUCKET, KEY, expires_in=300, filename='week "1".pdf')
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        self.assertIn(BUCKET.name, parsed.netloc + parsed.path)
        self.assertEqual(query["X-Amz-Algorithm"], ["AWS4-HMAC-SHA256"])
        self.assertEqual(query["X-Amz-Expires"], ["300"])
        self.assertEqual(query["response-content-disposition"], ['inline; filename="week 1.pdf"'])

        attachment = self.remote_storage.download_url(BUCKET, KEY, expires_in=60, filename="a.pdf", inline=False)
        attachment_query = parse_qs(urlparse(attachment).query)
        self.assertEqual(attachment_query["response-content-disposition"], ['attachment; filename="a.pdf"'])

        plain = parse_qs(urlparse(self.remote_storage.download_url(BUCKET, KEY, expires_in=60)).query)
        self.assertNotIn("response-content-disposition", plain)

    def test_cdn_url(self):
        """A CloudFront URL has a valid signature of the operator's private key."""
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cdn = RemoteCdn(
            domain="cdn.example.com", key_pair_id="K2TESTING", private_key=SecretStr(private_key_pem(private_key))
        )
        url = self.remote_storage.cdn_url(cdn, "slides/week 1.pdf", expires_in=300)

        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.netloc, "cdn.example.com")
        self.assertEqual(parsed.path, "/slides/week%201.pdf")
        self.assertEqual(query["Key-Pair-Id"], ["K2TESTING"])
        expires = int(query["Expires"][0])
        seconds_left = expires - datetime.now(timezone.utc).timestamp()
        self.assertTrue(290 <= seconds_left <= 301)

        # Rebuild the policy that CloudFront checks, and verify the signature with the public key.
        unsigned_url = f"https://{parsed.netloc}{parsed.path}"
        signer = CloudFrontSigner("K2TESTING", lambda message: b"")
        policy = signer.build_policy(unsigned_url, datetime.fromtimestamp(expires, tz=timezone.utc))
        signature = cloudfront_base64_decode(query["Signature"][0])
        # CloudFront signs urls with SHA-1, so the test verifies with SHA-1 too.
        sha1 = hashes.SHA1()  # nosec B303
        private_key.public_key().verify(signature, policy.encode("utf-8"), padding.PKCS1v15(), sha1)

    def test_cdn_url_needs_an_rsa_key(self):
        """A private key that is not an RSA key is refused, because CloudFront cannot verify its signatures."""
        private_key = ec.generate_private_key(ec.SECP256R1())
        cdn = RemoteCdn(
            domain="cdn.example.com", key_pair_id="K2TESTING", private_key=SecretStr(private_key_pem(private_key))
        )
        with self.assertRaises(RemoteStorageServiceError):
            self.remote_storage.cdn_url(cdn, KEY, expires_in=60)

    def test_refused_role_is_translated(self):
        """If AWS refuses the role, e.g. for a wrong external id, RemoteStorageServiceError is raised."""
        self.sts_stubber.add_client_error("assume_role", service_error_code="AccessDenied", http_status_code=403)
        with self.assertRaises(RemoteStorageServiceError):
            self.remote_storage.list_files(BUCKET)

    def test_s3_client_of(self):
        """A role's S3 client has the role's credentials, the bucket's region, and Signature Version 4."""
        self.s3_client_of_patcher.stop()
        credentials = assume_role_response()["Credentials"]
        client = S3RemoteStorageService.s3_client_of(credentials, "ca-central-1")
        self.assertEqual(client.meta.region_name, "ca-central-1")
        self.assertEqual(client.meta.config.signature_version, "s3v4")
        self.assertEqual(
            client._request_signer._credentials.access_key, "ASIATESTING000000000"
        )  # pylint: disable=protected-access
        self.s3_client_of.start()

    def test_sts_client_from_provider_session(self):
        """Without an STS client, one is created from the provider's session."""
        provider = AWSProvider(allow_in_tests=True)
        session = MagicMock()
        with patch.object(AWSProvider, "session", new=session), patch.object(AWSProvider, "ready", new=True):
            remote_storage = provider.remote_storage
            self.assertIsInstance(remote_storage, S3RemoteStorageService)
            self.assertIs(provider.remote_storage, remote_storage)
            self.assertTrue(remote_storage.ready)
            client = remote_storage.sts_client
        self.assertIs(client, session.client.return_value)
        self.assertEqual(session.client.call_args.args, ("sts",))

    def test_sts_client_without_session(self):
        """Without an AWS session, the STS client cannot be created."""
        provider = AWSProvider(allow_in_tests=True)
        with patch.object(AWSProvider, "session", new=None):
            with self.assertRaises(RemoteStorageServiceError):
                _ = S3RemoteStorageService(provider).sts_client

    def test_refused_in_unit_tests(self):
        """In the unit tests, a provider that is not explicitly allowed is not ready, and creates no client."""
        remote_storage = S3RemoteStorageService(AWSProvider())
        self.assertFalse(remote_storage.ready)
        with self.assertRaises(Exception):
            _ = remote_storage.sts_client
