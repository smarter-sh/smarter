"""
Test the private object storage of the platform, in memory and in AWS S3.

The tests cover :mod:`smarter.apps.core.infrastructure.services.storage` with the in-memory provider, and
:class:`~smarter.apps.core.infrastructure.providers.aws.storage.S3StorageService`. The S3 client is a real boto3 client
with fake credentials, and botocore's ``Stubber`` supplies its responses, so nothing reaches AWS. A presigned URL is
computed locally, without a request.
"""

import io
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import boto3
from botocore.config import Config
from botocore.credentials import Credentials, RefreshableCredentials
from botocore.response import StreamingBody
from botocore.stub import Stubber

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    StorageServiceError,
)
from smarter.apps.core.infrastructure.providers.aws import AWSProvider
from smarter.apps.core.infrastructure.providers.aws.storage import S3StorageService
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.storage import (
    MAX_PRESIGNED_URL_SECONDS,
    StorageObject,
)
from smarter.apps.core.infrastructure.signals import infrastructure_operation_failed
from smarter.common.conf import smarter_settings

from .base import InfrastructureTestBase

KEY = "data-exports/1/2/export.zip"
BUCKET = "exports.test.example.com"
STORAGE_MODULE = "smarter.apps.core.infrastructure.providers.aws.storage"


def s3_client():
    """
    Return a real S3 client with fake credentials, for botocore's ``Stubber``.

    :returns: The client.
    """
    return boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
        config=Config(signature_version="s3v4"),
    )


def temporary_credentials() -> RefreshableCredentials:
    """
    Return fake temporary credentials, like those of an IAM role, which botocore renews before they expire.

    :returns: The credentials, which expire in 20 minutes.
    """
    expiry = datetime.now(timezone.utc) + timedelta(minutes=20)
    metadata = {
        "access_key": "testing",
        "secret_key": "testing",
        "token": "testing",
        "expiry_time": expiry.isoformat(),
    }
    return RefreshableCredentials.create_from_metadata(
        metadata=metadata,
        refresh_using=lambda: metadata,
        method="assume-role-with-web-identity",
    )


class TestInMemoryStorageService(InfrastructureTestBase):
    """
    Test the operations that the platform's private storage has in every cloud.

    Private storage keeps the files that belong to a person, such as an export of their data. A file can be downloaded
    only with a presigned URL, which expires after seven days at most. An error of the storage is raised as the
    platform's own exception, and sends a signal. The tests use the in-memory provider's storage, and simulate an error
    with its ``fail`` attribute.
    """

    def setUp(self):
        super().setUp()
        self.storage = self.provider.storage

    def test_facade(self):
        """``infrastructure.storage`` is the provider's storage."""
        self.assertIs(infrastructure.storage, self.storage)
        self.assertEqual(self.storage.service_name, InfrastructureServiceNames.STORAGE)
        self.assertEqual(str(self.storage), "memory.storage")

    def test_put_presign_and_delete(self):
        """An object is saved, shared with a presigned URL, and deleted, even a second time."""
        self.storage.put_object(KEY, b"zip", content_type="application/zip")
        stored = self.storage.objects[KEY]
        self.assertEqual(stored.content, b"zip")
        self.assertEqual(stored.content_type, "application/zip")

        url = self.storage.presigned_url(KEY, expires_in=3600, filename="export.zip")
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["expires_in"], ["3600"])
        self.assertEqual(query["filename"], ["export.zip"])
        self.assertIn(self.storage.bucket, url)

        url_without_filename = self.storage.presigned_url(KEY, expires_in=60)
        self.assertNotIn("filename", url_without_filename)

        self.assertEqual(self.storage.get_object(KEY), b"zip")

        self.storage.delete_object(KEY)
        self.assertNotIn(KEY, self.storage.objects)
        # deleting an object that does not exist is not an error.
        self.storage.delete_object(KEY)

    def test_files_lists_and_copies(self):
        """A file is saved, listed by its folder, and copied."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.txt"
            path.write_bytes(b"four")
            self.storage.put_file("a/1.txt", path, "text/plain")
        self.storage.put_object("ab/2.txt", b"x")
        self.assertEqual(self.storage.list_objects("a/"), [StorageObject(key="a/1.txt", size=4)])
        self.storage.copy_object("a/1.txt", "b/1.txt")
        self.assertEqual(self.storage.get_object("b/1.txt"), b"four")

    def test_expiry_out_of_range(self):
        """A presigned URL that would last less than one second or more than seven days is refused."""
        for expires_in in (0, MAX_PRESIGNED_URL_SECONDS + 1):
            with self.assertRaises(StorageServiceError):
                self.storage.presigned_url(KEY, expires_in=expires_in)

    def test_not_ready(self):
        """Nothing is saved while the provider is not ready."""
        self.provider.ready = False
        with self.assertRaises(InfrastructureNotReadyError):
            self.storage.put_object(KEY, b"zip")
        self.assertEqual(self.storage.objects, {})

    def test_failures_are_translated(self):
        """An error of the storage is raised as StorageServiceError, and sends the failure signal."""
        events = self.capture(infrastructure_operation_failed)
        self.storage.fail = "the bucket is gone"
        for call in (
            lambda: self.storage.put_object(KEY, b"zip"),
            lambda: self.storage.presigned_url(KEY, expires_in=60),
            lambda: self.storage.delete_object(KEY),
        ):
            with self.assertRaises(StorageServiceError):
                call()
        operations = [event["operation"] for event in self.sent(events, infrastructure_operation_failed)]
        self.assertEqual(operations, ["put_object", "presigned_url", "delete_object"])


class TestS3StorageService(InfrastructureTestBase):
    """
    Test the requests with which the platform stores private files in AWS S3.

    Every object is saved encrypted. A presigned URL stops working when the credentials that signed it expire, so with
    the temporary credentials of an IAM role, the service signs with new ones (#1102). ``setUp()`` creates the service
    with a stubbed S3 client, which checks the parameters of each request. The tests of how the service creates its own
    client use a mock session instead.
    """

    def setUp(self):
        super().setUp()
        self.client = s3_client()
        self.stubber = Stubber(self.client)
        self.stubber.activate()
        self.addCleanup(self.stubber.deactivate)
        self.storage = S3StorageService(AWSProvider(), bucket=BUCKET, client=self.client)

    def test_list_and_copy(self):
        """Objects are listed by their prefix, and a copy of an object is encrypted."""
        saved_at = datetime(2026, 12, 24, tzinfo=timezone.utc)
        contents = [{"Key": "a/1.txt", "Size": 4, "LastModified": saved_at}]
        self.stubber.add_response("list_objects_v2", {"Contents": contents}, {"Bucket": BUCKET, "Prefix": "a/"})
        objects = self.storage.list_objects("a/")
        self.assertEqual(objects, [StorageObject(key="a/1.txt", size=4)])
        # last_modified is left out of the comparison above, so it is checked by itself.
        self.assertEqual(objects[0].last_modified, saved_at)
        expected = {
            "Bucket": BUCKET,
            "Key": "b/1.txt",
            "CopySource": {"Bucket": BUCKET, "Key": "a/1.txt"},
            "ServerSideEncryption": "AES256",
        }
        self.stubber.add_response("copy_object", {}, expected)
        self.storage.copy_object("a/1.txt", "b/1.txt")
        self.stubber.assert_no_pending_responses()

    def test_put_file(self):
        """A file is uploaded encrypted, with its content type."""
        with tempfile.NamedTemporaryFile() as file, patch.object(self.client, "upload_file") as upload_file:
            self.storage.put_file("a/1.txt", Path(file.name), "text/plain")
        options = {"ContentType": "text/plain", "ServerSideEncryption": "AES256"}
        upload_file.assert_called_once_with(file.name, BUCKET, "a/1.txt", ExtraArgs=options)

    def test_put_object(self):
        """An object is saved encrypted, with its content type."""
        self.stubber.add_response(
            "put_object",
            {},
            {
                "Bucket": BUCKET,
                "Key": KEY,
                "Body": b"zip",
                "ContentType": "application/zip",
                "ServerSideEncryption": "AES256",
            },
        )
        self.storage.put_object(KEY, b"zip", content_type="application/zip")
        self.stubber.assert_no_pending_responses()

    def test_get_object(self):
        """An object's contents are read."""
        body = StreamingBody(io.BytesIO(b"zip"), 3)
        self.stubber.add_response("get_object", {"Body": body}, {"Bucket": BUCKET, "Key": KEY})
        self.assertEqual(self.storage.get_object(KEY), b"zip")
        self.stubber.assert_no_pending_responses()

    def test_get_a_missing_object(self):
        """Reading an object that does not exist raises StorageServiceError."""
        self.stubber.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)
        with self.assertRaises(StorageServiceError):
            self.storage.get_object(KEY)

    def test_delete_object(self):
        """An object is deleted."""
        self.stubber.add_response("delete_object", {}, {"Bucket": BUCKET, "Key": KEY})
        self.storage.delete_object(KEY)
        self.stubber.assert_no_pending_responses()

    def test_presigned_url(self):
        """A presigned URL has a Signature Version 4, an expiry, and the name of the downloaded file."""
        url = self.storage.presigned_url(KEY, expires_in=86400, filename="export.zip")
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        self.assertIn(BUCKET, parsed.netloc + parsed.path)
        self.assertEqual(query["X-Amz-Algorithm"], ["AWS4-HMAC-SHA256"])
        self.assertEqual(query["X-Amz-Expires"], ["86400"])
        self.assertEqual(query["response-content-disposition"], ['attachment; filename="export.zip"'])

        quoted = parse_qs(urlparse(self.storage.presigned_url(KEY, expires_in=60, filename='week "1".zip')).query)
        self.assertEqual(quoted["response-content-disposition"], ['attachment; filename="week 1.zip"'])

        plain = parse_qs(urlparse(self.storage.presigned_url(KEY, expires_in=60)).query)
        self.assertNotIn("response-content-disposition", plain)

    def test_client_error_is_translated(self):
        """An S3 error, e.g. a missing bucket, is raised as StorageServiceError."""
        self.stubber.add_client_error("put_object", service_error_code="NoSuchBucket", http_status_code=404)
        with self.assertRaises(StorageServiceError):
            self.storage.put_object(KEY, b"zip")

    def test_default_bucket(self):
        """The bucket is the environment's private exports bucket, unless one is given."""
        storage = S3StorageService(AWSProvider(), client=self.client)
        self.assertEqual(storage.bucket, smarter_settings.aws_s3_exports_bucket_name)
        self.assertTrue(storage.bucket.startswith("exports."))
        self.assertTrue(storage.ready)

    def test_client_from_provider_session(self):
        """Without a client, one is created from the provider's session, with Signature Version 4."""
        provider = AWSProvider(allow_in_tests=True)
        session = MagicMock()
        with patch.object(AWSProvider, "session", new=session), patch.object(AWSProvider, "ready", new=True):
            storage = provider.storage
            self.assertIsInstance(storage, S3StorageService)
            self.assertIs(provider.storage, storage)
            self.assertTrue(storage.ready)
            client = storage.client
        self.assertIs(client, session.client.return_value)
        args, kwargs = session.client.call_args
        self.assertEqual(args, ("s3",))
        self.assertEqual(kwargs["config"].signature_version, "s3v4")

    def test_presigned_url_signs_with_fresh_temporary_credentials(self):
        """With temporary credentials, a URL is signed by a client of a new session (#1102)."""
        provider = AWSProvider(allow_in_tests=True)
        session = MagicMock()
        session.region_name = "us-east-1"
        session.get_credentials.return_value = temporary_credentials()
        fresh_session = MagicMock()
        fresh_client = fresh_session.client.return_value
        fresh_client.generate_presigned_url.return_value = "https://signed.example/export.zip"
        with (
            patch.object(AWSProvider, "session", new=session),
            patch.object(AWSProvider, "ready", new=True),
            patch.object(AWSProvider, "base", new=MagicMock(aws_profile="")),
            patch(f"{STORAGE_MODULE}.boto3.Session", return_value=fresh_session) as new_session,
        ):
            storage = S3StorageService(provider, bucket=BUCKET)
            url = storage.presigned_url(KEY, expires_in=3600)
        self.assertEqual(url, "https://signed.example/export.zip")
        new_session.assert_called_once_with(region_name="us-east-1", profile_name=None)
        args, kwargs = fresh_session.client.call_args
        self.assertEqual(args, ("s3",))
        self.assertEqual(kwargs["config"].signature_version, "s3v4")
        _, presign_kwargs = fresh_client.generate_presigned_url.call_args
        self.assertEqual(presign_kwargs["ExpiresIn"], 3600)
        session.client.return_value.generate_presigned_url.assert_not_called()

    def test_presigned_url_with_lasting_credentials(self):
        """With an access key pair, which does not expire, a URL is signed by the service's own client."""
        provider = AWSProvider(allow_in_tests=True)
        session = MagicMock()
        session.get_credentials.return_value = Credentials("testing", "testing")
        own_client = session.client.return_value
        own_client.generate_presigned_url.return_value = "https://signed.example/export.zip"
        with (
            patch.object(AWSProvider, "session", new=session),
            patch.object(AWSProvider, "ready", new=True),
            patch(f"{STORAGE_MODULE}.boto3.Session") as new_session,
        ):
            storage = S3StorageService(provider, bucket=BUCKET)
            storage.presigned_url(KEY, expires_in=3600)
            self.assertIs(storage.signing_client(), own_client)
        new_session.assert_not_called()
        own_client.generate_presigned_url.assert_called_once()

    def test_signing_client_without_session(self):
        """Without an AWS session, a URL is signed by the service's own client."""
        provider = AWSProvider(allow_in_tests=True)
        storage = S3StorageService(provider, bucket=BUCKET)
        own_client = MagicMock()
        storage._client = own_client  # pylint: disable=protected-access
        with patch.object(AWSProvider, "session", new=None):
            self.assertIs(storage.signing_client(), own_client)

    def test_client_without_session(self):
        """Without an AWS session, the client cannot be created."""
        provider = AWSProvider(allow_in_tests=True)
        with patch.object(AWSProvider, "session", new=None):
            with self.assertRaises(StorageServiceError):
                _ = S3StorageService(provider).client

    def test_refused_in_unit_tests(self):
        """In the unit tests, a provider that is not explicitly allowed is not ready, and creates no client."""
        storage = S3StorageService(AWSProvider())
        self.assertFalse(storage.ready)
        with self.assertRaises(Exception):
            _ = storage.client
