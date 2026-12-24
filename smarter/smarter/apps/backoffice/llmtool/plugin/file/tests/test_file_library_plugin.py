# pylint: disable=too-many-public-methods,protected-access
"""
Unit tests for :py:class:`smarter.apps.backoffice.llmtool.plugin.file.file_library.FileLibraryPlugin`.

They also cover :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataFileLibrary`, which stores its configuration,
and the manifest's spec.

The shared fixture is a FileLibraryPlugin, from ``./data/file-library-plugin.yaml``, whose bucket is served by the
in-memory provider's remote storage (:class:`~smarter.apps.core.infrastructure.providers.memory.InMemoryProvider`), so no
AWS account is reached. Each test puts the same files in it, through the role and external id of the plugin.
"""

import copy
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from unittest import mock

from cache_results import lazy_cache
from django.core import signing
from pydantic import BaseModel, ValidationError

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.backoffice.llmtool.chat_session import chat_session_context
from smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin import (
    SAMFileLibraryPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.controller import (
    PLUGIN_MAP,
    PLUGIN_META_CLASS_MAP,
    SAM_MAP,
    PluginController,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.const import (
    DOWNLOAD_SECONDS,
    EXTERNAL_ID_PREFIX,
    MANIFEST_KIND,
    PLATFORM_FILES_PREFIX,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.enum import (
    FileLibrarySourceType,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    BUCKET_PATTERN,
    FileLibraryCloudFront,
    FileLibraryData,
    FileLibraryDropboxSource,
    FileLibraryFilters,
    FileLibraryGoogleDriveSource,
    FileLibraryOneDriveSource,
    FileLibraryPlatformSource,
    FileLibraryS3Source,
    FileLibrarySource,
    content_type_of,
    matches_pattern,
    normalize_content_types,
    normalize_extensions,
    normalize_prefix,
)
from smarter.apps.backoffice.llmtool.models import (
    PLUGIN_DATA_MAP,
    PluginDataFileLibrary,
    PluginMeta,
)
from smarter.apps.backoffice.llmtool.models.plugin_data_file_library import (
    new_external_id,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    LINK_SALT,
    FileLibraryPlugin,
    FileLink,
    SmarterFileLibraryPluginError,
    matching_files,
    words_of,
)
from smarter.apps.backoffice.llmtool.plugin.request import (
    FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS,
)
from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import (
    PluginTestBase,
    capture_request_signals,
    get_test_data,
    roles,
)
from smarter.apps.backoffice.llmtool.serializers import PluginFileLibrarySerializer
from smarter.apps.backoffice.llmtool.tests.factories import secret_factory
from smarter.apps.backoffice.prompt.models import FileEvent, Prompt
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.core.infrastructure.services.remote_storage import RemoteFile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

LOGGER = "smarter.apps.backoffice.llmtool.plugin.file.file_library"
INFRASTRUCTURE = "smarter.apps.backoffice.llmtool.plugin.file.file_library.infrastructure"
"""The infrastructure facade, as the plugin's module imported it: the tests replace it with the in-memory provider's."""
RANDOM = "smarter.apps.backoffice.llmtool.plugin.file.file_library._random"
"""The plugin's random number generator, which shuffles the files before the selection rule sorts them."""

CLOUDFRONT_KEY_SECRET = "test_file_library_cloudfront_key"
CLOUDFRONT_KEY = "test-cloudfront-private-key"


def day(number: int) -> datetime:
    """Return a day of January 2026, as the time a file was written."""
    return datetime(2026, 1, number, tzinfo=timezone.utc)


FILES: tuple[tuple[str, int], ...] = (
    ("slides/week-1.pdf", 5),
    ("slides/week-2.pdf", 12),
    ("slides/week-3.pdf", 19),
    ("slides/diagrams/network.png", 2),
    ("slides/notes.txt", 26),
)
"""
The files in the bucket, and the day of January 2026 on which each was written.

The fixture's filters permit pdf and png, so the notes are never shown.
"""
OUTSIDE_THE_PREFIX = "handouts/week-1.pdf"
"""A file of the bucket outside the fixture's prefix, slides/."""

PLATFORM_SOURCE = {"platform": {"prefix": f"{PLATFORM_FILES_PREFIX}syllabi/"}}
"""The source of a plugin of the platform's own bucket: a folder under stackademy/."""
PLATFORM_FILES: tuple[str, ...] = (
    f"{PLATFORM_FILES_PREFIX}syllabi/CS101-introduction-to-computer-science.pdf",
    f"{PLATFORM_FILES_PREFIX}syllabi/CS301-machine-learning.pdf",
    f"{PLATFORM_FILES_PREFIX}handouts/sql-cheat-sheet.pdf",
)
"""Stackademy's files in the platform's bucket.

The handout is outside the platform plugin's folder.
"""


class TestFileLibraryPlugin(PluginTestBase):
    """Test FileLibraryPlugin, using a shared FileLibraryPlugin fixture."""

    sql_fixtures = False
    api_fixtures = False

    file_library_yaml: SmarterDictType
    file_library_plugin: FileLibraryPlugin
    llmclient: LLMClient

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.file_library_yaml = get_test_data("file-library-plugin.yaml")
        cls.file_library_plugin = FileLibraryPlugin(
            manifest=cls.file_library_manifest("test_file_library_plugin"), user_profile=cls.user_profile
        )
        cls.llmclient = LLMClient.objects.create(
            name=f"test_file_library_plugin_{cls.hash_suffix}", user_profile=cls.user_profile
        )

    @classmethod
    def tearDownClass(cls):
        Prompt.objects.filter(llmclient=cls.llmclient).delete()
        cls.llmclient.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        # the listings are cached, and each test puts the files in a new in-memory bucket.
        lazy_cache.clear()
        # the plugin shuffles the files before its selection rule sorts them. Keep the bucket's order, so that
        # files that the rule ranks alike come in a predictable order.
        random_patcher = mock.patch(RANDOM)
        random_patcher.start()
        self.addCleanup(random_patcher.stop)
        self.provider = InMemoryProvider()
        self.storage = self.provider.remote_storage
        self.use_provider(self.provider)
        self.fill_bucket(self.load())
        self.addCleanup(FileEvent.objects.filter(plugin_id=self.file_library_plugin.id).delete)

    @classmethod
    def file_library_manifest_dict(cls, name: str, **file_library_data) -> SmarterDictType:
        """Return a FileLibraryPlugin manifest dict, optionally replacing its fileLibraryData fields."""
        data = copy.deepcopy(cls.file_library_yaml)
        data["metadata"]["name"] = name
        for key, value in file_library_data.items():
            if value is None:
                data["spec"]["fileLibraryData"].pop(key, None)
            else:
                data["spec"]["fileLibraryData"][key] = value
        return data

    @classmethod
    def file_library_manifest(cls, name: str, **kwargs) -> SAMFileLibraryPlugin:
        """Return a FileLibraryPlugin Pydantic manifest."""
        return SAMFileLibraryPlugin(**cls.file_library_manifest_dict(name, **kwargs))

    def use_provider(self, provider: InMemoryProvider, ready: bool = True) -> mock.MagicMock:
        """Give the plugin's module the in-memory provider's remote storage, in place of AWS."""
        infrastructure = mock.MagicMock(ready=ready, remote_storage=provider.remote_storage, provider=provider)
        patcher = mock.patch(INFRASTRUCTURE, infrastructure)
        patcher.start()
        self.addCleanup(patcher.stop)
        return infrastructure

    def fill_bucket(self, plugin: FileLibraryPlugin) -> None:
        """Put the test files in the plugin's bucket, readable through its role and external id."""
        plugin_data = plugin.plugin_data
        assert plugin_data is not None
        bucket = plugin_data.remote_bucket
        for key, number in FILES:
            self.storage.add_file(bucket, key, size=1000 + number, last_modified=day(number))
        self.storage.add_file(bucket, OUTSIDE_THE_PREFIX, last_modified=day(28))

    def load(self) -> FileLibraryPlugin:
        """Return a fresh instance of the shared plugin, loaded from the database."""
        return FileLibraryPlugin(plugin_id=self.file_library_plugin.id, user_profile=self.user_profile)

    def new_plugin(self, name: str, **file_library_data) -> FileLibraryPlugin:
        """Create a throwaway plugin, with the test files in its bucket, which is deleted when the test ends."""
        plugin = FileLibraryPlugin(
            manifest=self.file_library_manifest(name, **file_library_data), user_profile=self.user_profile
        )
        self.addCleanup(self.delete_plugin_by_id, plugin.id)
        self.fill_bucket(plugin)
        return plugin

    def new_prompt(self) -> Prompt:
        """Create a chat session, which is deleted when the test ends."""
        prompt = Prompt.objects.create(
            session_key=f"test_file_library_{secrets.token_urlsafe(16)}",
            llmclient=self.llmclient,
            user_profile=self.user_profile,
            url="https://www.example.com/course",
            ip_address="192.1.1.1",
            user_agent="unit test",
        )
        self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        return prompt

    def call(self, function_args: Any, plugin: Optional[FileLibraryPlugin] = None, chat_session_id=None) -> Any:
        """Run a tool call, in a chat session if one is given."""
        with chat_session_context(chat_session_id):
            retval = (plugin or self.load()).tool_call_fetch_plugin_response(function_args)
        return retval

    @staticmethod
    def names(files: list[SmarterDictType]) -> list[str]:
        """Return the names of the files that a tool call returned."""
        return [described["name"] for described in files]

    def add_events(self, key: str, event: str, count: int, prompt: Prompt, when: Optional[datetime] = None) -> None:
        """Record a file as shown or opened, count times, optionally at a given time."""
        # the plugin's id is None only before it is saved, and the test's plugin is saved in setUpClass.
        plugin_id = self.file_library_plugin.id
        if plugin_id is None:
            raise AssertionError("the test's FileLibraryPlugin has no id")
        for _ in range(count):
            file_event = FileEvent.objects.create(prompt=prompt, plugin_id=plugin_id, key=key, event=event)
            if when is not None:
                FileEvent.objects.filter(pk=file_event.pk).update(created_at=when)

    # =========================================================================
    # registration and configuration
    # =========================================================================
    def test_000_fixtures(self):
        """Test the class fixtures themselves."""
        self.assertTrue(self.file_library_plugin.ready)
        assert self.file_library_plugin.id is not None
        self.assertTrue(PluginMeta.objects.filter(id=self.file_library_plugin.id, plugin_class="filelibrary").exists())
        self.assertTrue(PluginDataFileLibrary.objects.filter(plugin_id=self.file_library_plugin.id).exists())

    def test_registration(self):
        """Test that FileLibraryPlugin is registered with the plugin controller, data map and cli brokers."""
        self.assertIs(FileLibraryPlugin.SAMPluginType, SAMFileLibraryPlugin)
        self.assertEqual(self.file_library_plugin.kind, MANIFEST_KIND)
        self.assertEqual(MANIFEST_KIND, "FileLibraryPlugin")
        self.assertIs(PLUGIN_MAP[SAMKinds.FILE_LIBRARY_PLUGIN.value], FileLibraryPlugin)
        self.assertIs(PLUGIN_META_CLASS_MAP["filelibrary"], FileLibraryPlugin)
        self.assertIs(SAM_MAP[SAMKinds.FILE_LIBRARY_PLUGIN.value], SAMFileLibraryPlugin)
        self.assertIs(PLUGIN_DATA_MAP[SAMKinds.FILE_LIBRARY_PLUGIN.value], PluginDataFileLibrary)
        self.assertIs(Brokers.get_broker(SAMKinds.FILE_LIBRARY_PLUGIN.value), SAMFileLibraryPluginBroker)
        plugin = self.load()
        self.assertEqual(plugin.data_key, "fileLibraryData")
        self.assertIs(plugin.plugin_data_class, PluginDataFileLibrary)
        self.assertIs(plugin.plugin_data_serializer_class, PluginFileLibrarySerializer)
        self.assertIsInstance(plugin.plugin_data_serializer, PluginFileLibrarySerializer)
        self.assertEqual(plugin.plugin_meta.kind, SAMKinds.FILE_LIBRARY_PLUGIN)  # type: ignore[union-attr]

    def test_plugin_controller(self):
        """Test that the plugin controller instantiates a FileLibraryPlugin."""
        assert self.file_library_plugin.id is not None
        plugin_meta = PluginMeta.objects.get(id=self.file_library_plugin.id)
        controller = PluginController(user_profile=self.user_profile, plugin_meta=plugin_meta)
        self.assertIsInstance(controller.plugin, FileLibraryPlugin)
        controller = PluginController(user_profile=self.user_profile, manifest=self.file_library_manifest("x"))
        self.assertEqual(controller.plugin_class, "filelibrary")

    def test_answer_is_not_cacheable(self):
        """A FileLibraryPlugin's answers name the chat session, so an answer that used one is never cached."""
        self.assertFalse(FileLibraryPlugin.answer_is_cacheable)
        self.assertTrue(PLUGIN_MAP[SAMKinds.STATIC_PLUGIN.value].answer_is_cacheable)

    def test_plugin_is_selected_for_a_prompt(self):
        """The plugin selector decides whether the plugin joins a prompt, as for every other plugin."""
        plugin = self.load()
        self.assertTrue(plugin.selected(user=self.admin_user, input_text="show me this week's slides"))

    def test_plugin_data(self):
        """Test that the manifest is stored in the plugin data, with an external id that Smarter generated."""
        plugin_data = self.load().plugin_data
        assert plugin_data is not None
        self.assertEqual(plugin_data.bucket, "acme-course-files")
        self.assertEqual(plugin_data.region, "us-east-1")
        self.assertEqual(plugin_data.prefix, "slides/")
        self.assertEqual(plugin_data.role_arn, "arn:aws:iam::111122223333:role/smarter-file-library")
        self.assertEqual(plugin_data.selection, "newest")
        self.assertEqual(plugin_data.extensions, ["pdf", "png"])
        self.assertEqual(plugin_data.content_types, [])
        self.assertEqual((plugin_data.limit, plugin_data.cache_ttl), (3, 600))
        self.assertTrue(plugin_data.external_id.startswith(EXTERNAL_ID_PREFIX))
        self.assertEqual(len(plugin_data.external_id), len(EXTERNAL_ID_PREFIX) + 32)
        self.assertFalse(plugin_data.uses_cloudfront)
        self.assertEqual(plugin_data.return_data_keys, [])
        bucket = plugin_data.remote_bucket
        self.assertEqual(
            (bucket.name, bucket.region, bucket.role_arn, bucket.external_id),
            (plugin_data.bucket, plugin_data.region, plugin_data.role_arn, plugin_data.external_id),
        )
        # the configuration that the plugin reports names neither the role nor the external id.
        sanitized = json.dumps(plugin_data.sanitized_return_data())
        self.assertNotIn(plugin_data.role_arn, sanitized)
        self.assertNotIn(plugin_data.external_id, sanitized)
        self.assertTrue(plugin_data.validate())
        self.assertEqual(
            PluginDataFileLibrary.get_cached_data_by_plugin(self.file_library_plugin.plugin_meta, invalidate=True),  # type: ignore[arg-type]
            plugin_data,
        )
        self.assertEqual(PluginDataFileLibrary.get_cached_object(pk=plugin_data.pk), plugin_data)

    def test_each_plugin_has_its_own_external_id(self):
        """Each plugin gets an external id of its own, which a new manifest never changes."""
        plugin = self.new_plugin("test_file_library_second_plugin")
        external_id = plugin.plugin_data.external_id  # type: ignore[union-attr]
        self.assertNotEqual(external_id, self.load().plugin_data.external_id)  # type: ignore[union-attr]
        self.assertNotEqual(new_external_id(), new_external_id())
        updated = FileLibraryPlugin(
            manifest=self.file_library_manifest("test_file_library_second_plugin", limit=2),
            user_profile=self.user_profile,
        )
        updated_data = PluginDataFileLibrary.objects.get(plugin_id=updated.id)
        self.assertEqual(updated_data.limit, 2)
        self.assertEqual(updated_data.external_id, external_id)

    def test_plugin_data_validate(self):
        """Test that invalid plugin data is rejected."""
        plugin_data = self.load().plugin_data
        for field, value in (
            ("selection", "popular"),
            ("limit", 0),
            ("limit", 21),
            ("limit", True),
            ("cache_ttl", -1),
            ("bucket", "Not A Bucket"),
            ("region", "east"),
            ("role_arn", "arn:aws:iam::1234:role/x"),
            ("extensions", ["p d f"]),
            ("content_types", ["image"]),
            ("cloudfront_domain", "not a domain"),
        ):
            data = copy.copy(plugin_data)
            setattr(data, field, value)
            if field == "cloudfront_domain":
                data.cloudfront_key_pair_id = "K2JCJMDEHXQW5F"  # type: ignore[union-attr]
                data.cloudfront_private_key_secret_name = CLOUDFRONT_KEY_SECRET  # type: ignore[union-attr]
            with self.assertRaises(SmarterValueError, msg=field):
                data.validate()  # type: ignore[union-attr]
        data = copy.copy(plugin_data)
        data.cloudfront_domain = "files.example.com"  # type: ignore[union-attr]
        data.cloudfront_key_pair_id = "K2JCJMDEHXQW5F"  # type: ignore[union-attr]
        data.cloudfront_private_key_secret_name = None  # type: ignore[union-attr]
        with self.assertRaises(SmarterValueError):
            data.validate()  # type: ignore[union-attr]

    def test_plugin_data_save_normalizes_and_rejects(self):
        """Saving normalizes the prefix and filters, and rejects filters that can't be normalized."""
        plugin_data = PluginDataFileLibrary.objects.get(plugin_id=self.file_library_plugin.id)
        plugin_data.prefix = "/slides/"
        plugin_data.extensions = [".PDF", "png", "pdf"]
        plugin_data.content_types = ["Image/*"]
        plugin_data.save()
        plugin_data.refresh_from_db()
        self.assertEqual(plugin_data.prefix, "slides/")
        self.assertEqual(plugin_data.extensions, ["pdf", "png"])
        self.assertEqual(plugin_data.content_types, ["image/*"])
        plugin_data.content_types = []
        plugin_data.save()
        plugin_data.extensions = "pdf"
        with self.assertRaises(SmarterValueError):
            plugin_data.save()

    def test_permits(self):
        """The filters permit a file under the prefix, with a permitted extension and content type."""
        plugin_data = copy.copy(self.load().plugin_data)
        assert plugin_data is not None
        self.assertTrue(plugin_data.permits("slides/week-1.pdf"))
        self.assertTrue(plugin_data.permits("slides/diagrams/network.PNG"))
        self.assertFalse(plugin_data.permits("slides/notes.txt"))
        self.assertFalse(plugin_data.permits("slides/README"))
        self.assertFalse(plugin_data.permits(OUTSIDE_THE_PREFIX))
        plugin_data.extensions = []
        plugin_data.content_types = ["image/*"]
        self.assertTrue(plugin_data.permits("slides/diagrams/network.png"))
        self.assertFalse(plugin_data.permits("slides/week-1.pdf"))
        plugin_data.content_types = ["application/pdf"]
        self.assertTrue(plugin_data.permits("slides/week-1.pdf"))
        plugin_data.content_types = []
        self.assertTrue(plugin_data.permits("slides/notes.txt"))

    def test_manifest_round_trip(self):
        """Test that the plugin serializes to a manifest equal to the one it was created from."""
        plugin = self.load()
        manifest = plugin.manifest
        self.assertIsInstance(manifest, SAMFileLibraryPlugin)
        data = manifest.spec.fileLibraryData  # type: ignore[union-attr]
        self.assertEqual(data, self.file_library_manifest("x").spec.fileLibraryData)
        with self.assertRaises(Exception):
            plugin.to_json(version="v2")

    def test_manifest_round_trip_with_cloudfront(self):
        """A CloudFront distribution round-trips, with the name of its key's Secret."""
        s3 = copy.deepcopy(self.file_library_yaml["spec"]["fileLibraryData"]["source"])
        s3["s3"]["cloudfront"] = {
            "domain": "files.example.com",
            "keyPairId": "K2JCJMDEHXQW5F",
            "privateKey": CLOUDFRONT_KEY_SECRET,
        }
        plugin = self.new_plugin("test_file_library_cloudfront_round_trip", source=s3)
        reloaded = FileLibraryPlugin(plugin_id=plugin.id, user_profile=self.user_profile)
        cloudfront = reloaded.manifest.spec.fileLibraryData.source.s3.cloudfront  # type: ignore[union-attr]
        assert cloudfront is not None
        self.assertEqual(cloudfront.privateKey, CLOUDFRONT_KEY_SECRET)
        self.assertTrue(reloaded.plugin_data.uses_cloudfront)  # type: ignore[union-attr]

    def test_example_manifest(self):
        """Test that the example manifest is valid, and needs no real account."""
        example = FileLibraryPlugin.example_manifest()
        manifest = SAMFileLibraryPlugin(**example)  # type: ignore[arg-type]
        self.assertEqual(manifest.spec.fileLibraryData.selection, "newest")
        s3 = manifest.spec.fileLibraryData.source.s3
        assert s3 is not None
        self.assertEqual(s3.bucket, "example-course-files")
        self.assertEqual(example["status"]["platformAccountId"], "000000000000")

    # =========================================================================
    # manifest validation
    # =========================================================================
    def test_spec_defaults(self):
        """Test the defaults of the manifest spec."""
        s3 = FileLibraryS3Source(
            bucket="acme-course-files", region="us-east-1", roleArn="arn:aws:iam::111122223333:role/r"
        )
        self.assertEqual(s3.prefix, "")
        self.assertIsNone(s3.cloudfront)
        data = FileLibraryData(source={"s3": s3})  # type: ignore[arg-type]
        self.assertEqual(data.selection, "random")
        self.assertEqual((data.limit, data.cacheTtl), (5, 3600))
        self.assertIsNone(data.filters.extensions)

    def test_spec_validation(self):
        """Test that the manifest spec validates and normalizes its source and filters."""
        s3 = FileLibraryS3Source(
            bucket=" ACME-Course-Files ",
            region="CA-Central-1",
            prefix="/slides/",
            roleArn="arn:aws:iam::111122223333:role/path/smarter-file-library",
        )
        self.assertEqual((s3.bucket, s3.region, s3.prefix), ("acme-course-files", "ca-central-1", "slides/"))
        filters = FileLibraryFilters(extensions=[".PDF", "pdf", "png"], contentTypes=["Image/*", "application/pdf"])
        self.assertEqual(filters.extensions, ["pdf", "png"])
        self.assertEqual(filters.contentTypes, ["image/*", "application/pdf"])
        cloudfront = FileLibraryCloudFront(
            domain="D111111abcdef8.cloudfront.net", keyPairId="K2JCJMDEHXQW5F", privateKey=" cloudfront_key "
        )
        self.assertEqual(
            (cloudfront.domain, cloudfront.privateKey), ("d111111abcdef8.cloudfront.net", "cloudfront_key")
        )
        valid_s3 = {"bucket": "acme-course-files", "region": "us-east-1", "roleArn": "arn:aws:iam::111122223333:role/r"}
        invalid_cases: list[tuple[type[BaseModel], SmarterDictType]] = [
            (FileLibraryS3Source, {**valid_s3, "bucket": "ab"}),
            (FileLibraryS3Source, {**valid_s3, "bucket": "-acme"}),
            (FileLibraryS3Source, {**valid_s3, "region": "useast1"}),
            (FileLibraryS3Source, {**valid_s3, "roleArn": "arn:aws:iam::111122223333:user/someone"}),
            (FileLibraryS3Source, {**valid_s3, "prefix": "x" * 1025}),
            (FileLibraryS3Source, {**valid_s3, "prefix": 7}),
            (FileLibraryFilters, {"extensions": ["p df"]}),
            (FileLibraryFilters, {"extensions": ["pdf"] * 51}),
            (FileLibraryFilters, {"contentTypes": ["pdf"]}),
            (FileLibraryCloudFront, {"domain": "not a domain", "keyPairId": "K2JCJMDEHXQW5F", "privateKey": "k"}),
            (FileLibraryCloudFront, {"domain": "files.example.com", "keyPairId": "k2", "privateKey": "k"}),
            (FileLibraryCloudFront, {"domain": "files.example.com", "keyPairId": "K2JCJMDEHXQW5F", "privateKey": " "}),
            (
                FileLibraryCloudFront,
                {"domain": "files.example.com", "keyPairId": "K2JCJMDEHXQW5F", "privateKey": "-----BEGIN KEY"},
            ),
            (FileLibraryData, {"source": {"s3": valid_s3}, "selection": "popular"}),
            (FileLibraryData, {"source": {"s3": valid_s3}, "limit": 0}),
            (FileLibraryData, {"source": {"s3": valid_s3}, "limit": 21}),
            (FileLibraryData, {"source": {"s3": valid_s3}, "cacheTtl": -1}),
        ]
        for model, kwargs in invalid_cases:
            with self.assertRaises((ValidationError, SAMValidationError), msg=kwargs):
                model(**kwargs)

    def test_platform_source(self):
        """A platform source names only a folder under stackademy/, and a source is exactly one of s3 and platform."""
        platform = FileLibraryPlatformSource(prefix=f"/{PLATFORM_FILES_PREFIX}syllabi/")
        self.assertEqual(platform.prefix, f"{PLATFORM_FILES_PREFIX}syllabi/")
        self.assertEqual(FileLibraryPlatformSource(prefix=PLATFORM_FILES_PREFIX).prefix, PLATFORM_FILES_PREFIX)
        source = FileLibrarySource(platform=platform)
        self.assertEqual(source.source_type, FileLibrarySourceType.PLATFORM.value)
        s3 = FileLibraryS3Source(
            bucket="acme-course-files", region="us-east-1", roleArn="arn:aws:iam::111122223333:role/r"
        )
        self.assertEqual(FileLibrarySource(s3=s3).source_type, FileLibrarySourceType.S3.value)
        for prefix in ("", "static/", "stackademy", "stackademy-other/", "uploads/stackademy/", 7):
            with self.assertRaises((ValidationError, SAMValidationError), msg=prefix):
                FileLibraryPlatformSource(prefix=prefix)  # type: ignore[arg-type]
        for kwargs in ({}, {"s3": s3, "platform": platform}):
            with self.assertRaises((ValidationError, SAMValidationError), msg=kwargs):
                FileLibrarySource(**kwargs)  # type: ignore[arg-type]

    def test_normalizers(self):
        """Test the normalizers of the prefix and filters, and the content types of files."""
        self.assertEqual(normalize_prefix(None), "")
        self.assertEqual(normalize_extensions(None), [])
        self.assertEqual(normalize_content_types(None), [])
        for normalizer in (normalize_extensions, normalize_content_types):
            with self.assertRaises(ValueError):
                normalizer("pdf")
        with self.assertRaises(ValueError):
            normalize_content_types(["image/png"] * 51)
        with self.assertRaises(ValueError):
            matches_pattern(None, BUCKET_PATTERN, "bucket")
        self.assertEqual(content_type_of("slides/week-1.pdf"), "application/pdf")
        self.assertEqual(content_type_of("slides/diagrams/network.png"), "image/png")
        self.assertEqual(content_type_of("slides/README"), "application/octet-stream")

    # =========================================================================
    # matching
    # =========================================================================
    def test_words_of(self):
        """The separators of folders and file names count as spaces."""
        self.assertEqual(words_of("slides/Week-1_intro.pdf"), ["slides", "week", "1", "intro", "pdf"])
        self.assertEqual(words_of("  "), [])

    def test_matching_files(self):
        """Every word must start a word of the key, or else the files that match the most words are kept."""
        files = [RemoteFile(key=key, size=1, last_modified=day(number)) for key, number in FILES]
        keys = [remote_file.key for remote_file in matching_files(files, "week 2 slide")]
        self.assertEqual(keys, ["slides/week-2.pdf"])
        keys = [remote_file.key for remote_file in matching_files(files, "network diagram")]
        self.assertEqual(keys, ["slides/diagrams/network.png"])
        # no file matches both words, so the files that match one of them are kept.
        keys = [remote_file.key for remote_file in matching_files(files, "week 9")]
        self.assertEqual(keys, ["slides/week-1.pdf", "slides/week-2.pdf", "slides/week-3.pdf"])
        self.assertEqual(matching_files(files, "syllabus"), [])
        self.assertEqual(matching_files(files, ""), files)
        self.assertEqual(matching_files(files, "x" * 300), [])

    # =========================================================================
    # the tool
    # =========================================================================
    def test_custom_tool(self):
        """The tool takes optional words and a count, up to the plugin's limit."""
        tool = self.load().custom_tool
        assert tool is not None
        function = tool["function"]
        self.assertEqual(function["parameters"]["required"], [])
        self.assertEqual(function["parameters"]["properties"]["count"]["maximum"], 3)
        self.assertIn("The slides and handouts of a course", function["description"])
        self.assertIn("![name](url)", function["description"])

    def test_find(self):
        """A tool call returns the newest permitted files under the prefix, with links to Smarter."""
        files = self.call({})
        self.assertEqual(self.names(files), ["week-3.pdf", "week-2.pdf", "week-1.pdf"])
        first = files[0]
        self.assertEqual(first["folder"], "slides")
        self.assertEqual(first["type"], "application/pdf")
        self.assertEqual(first["size"], 1019)
        self.assertEqual(first["modified"], day(19).isoformat())
        self.assertTrue(first["url"].startswith(smarter_settings.environment_url.rstrip("/") + "/files/"))
        link = FileLink.from_token(first["url"].rstrip("/").rsplit("/", 1)[-1])
        self.assertEqual(
            (link.plugin_id, link.key, link.chat_session_id), (self.file_library_plugin.id, "slides/week-3.pdf", None)
        )
        self.assertEqual(self.storage.assumed_roles[-1][1], self.load().plugin_data.external_id)  # type: ignore[union-attr]

    def test_find_with_words_and_count(self):
        """The LLM's words and count narrow the files, as a dict or as OpenAI's JSON string."""
        self.assertEqual(self.names(self.call({"match": "network"})), ["network.png"])
        self.assertEqual(self.names(self.call('{"match": "week", "count": 1}')), ["week-3.pdf"])
        self.assertEqual(len(self.call({"count": 50})), 3)
        for count in (0, -1, True, "2", None):
            self.assertEqual(len(self.call({"count": count})), 3, count)
        for function_args in ("", "not json", "[1]", None, {"match": 7}):
            self.assertEqual(len(self.call(function_args)), 3, function_args)
        self.assertEqual(self.call({"match": "syllabus"}), [])

    def test_find_records_what_it_showed(self):
        """In a chat session, each file that a tool call returns is recorded as shown, and its link names the session."""
        prompt = self.new_prompt()
        files = self.call({"count": 2}, chat_session_id=prompt.id)
        shown = FileEvent.objects.filter(prompt=prompt, event=FileEvent.Events.SHOWN).order_by("key")
        self.assertEqual([event.key for event in shown], ["slides/week-2.pdf", "slides/week-3.pdf"])
        link = FileLink.from_token(files[0]["url"].rstrip("/").rsplit("/", 1)[-1])
        self.assertEqual(link.chat_session_id, prompt.id)
        # outside a chat session, nothing is recorded.
        self.call({})
        self.assertEqual(FileEvent.objects.filter(plugin_id=self.file_library_plugin.id).count(), 2)

    def test_selection_rules(self):
        """Each selection rule orders the permitted files as its name says."""
        prompt = self.new_prompt()
        self.add_events("slides/week-1.pdf", FileEvent.Events.SHOWN, 3, prompt)
        self.add_events("slides/week-2.pdf", FileEvent.Events.SHOWN, 1, prompt)
        self.add_events("slides/week-1.pdf", FileEvent.Events.OPENED, 1, prompt, when=day(20))
        self.add_events("slides/diagrams/network.png", FileEvent.Events.OPENED, 2, prompt, when=day(10))
        # the bucket's order, which the shuffle keeps in these tests, is by key.
        cases = (
            ("random", ["network.png", "week-1.pdf", "week-2.pdf", "week-3.pdf"]),
            ("newest", ["week-3.pdf", "week-2.pdf", "week-1.pdf", "network.png"]),
            ("oldest", ["network.png", "week-1.pdf", "week-2.pdf", "week-3.pdf"]),
            ("mostShown", ["week-1.pdf", "week-2.pdf", "network.png", "week-3.pdf"]),
            ("leastShown", ["network.png", "week-3.pdf", "week-2.pdf", "week-1.pdf"]),
            ("mostOpened", ["network.png", "week-1.pdf", "week-2.pdf", "week-3.pdf"]),
            ("recentlyOpened", ["week-1.pdf", "network.png", "week-2.pdf", "week-3.pdf"]),
        )
        plugin = self.load()
        plugin_data = plugin.plugin_data
        assert plugin_data is not None
        files = [remote_file for remote_file in plugin.files() if plugin_data.permits(remote_file.key)]
        for selection, expected in cases:
            with self.subTest(selection=selection):
                plugin_data.selection = selection
                chosen = plugin.select_files(files, 4)
                self.assertEqual([remote_file.key.rsplit("/", 1)[-1] for remote_file in chosen], expected)

    def test_files_shuffled_before_sorting(self):
        """The files are shuffled before the rule sorts them, so that files that it ranks alike come in any order."""
        plugin = self.load()
        files = plugin.files()
        with mock.patch(RANDOM) as random:
            plugin.select_files(files, 2)
        random.shuffle.assert_called_once()

    # =========================================================================
    # the listing
    # =========================================================================
    def test_listing_is_cached(self):
        """The listing is cached for cacheTtl, so a second tool call assumes no role."""
        self.call({})
        self.call({"match": "week"})
        self.assertEqual(len(self.storage.assumed_roles), 1)

    def test_listing_cache_disabled(self):
        """With cacheTtl 0, every tool call lists the bucket."""
        plugin = self.new_plugin("test_file_library_no_cache", cacheTtl=0)
        self.call({}, plugin=plugin)
        self.call({}, plugin=plugin)
        self.assertEqual(len(self.storage.assumed_roles), 2)

    def test_listing_failure_is_not_cached(self):
        """A bucket that can't be listed returns no files, logs why, and is listed again on the next call."""
        self.storage.fail = "AccessDenied: not authorized to perform sts:AssumeRole"
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            self.assertEqual(self.call({}), [])
        self.assertIn("could not list bucket acme-course-files", logs.output[0])
        self.assertIn("sts:ExternalId", logs.output[0])
        self.storage.fail = None
        self.assertEqual(len(self.call({})), 3)

    def test_wrong_external_id(self):
        """A role that trusts another external id lets the plugin list nothing, as an operator's trust policy would."""
        plugin = self.new_plugin("test_file_library_wrong_external_id")
        self.storage.buckets.clear()
        with self.assertLogs(LOGGER, level="WARNING"):
            self.assertEqual(self.call({}, plugin=plugin), [])

    def test_infrastructure_not_ready(self):
        """Without a ready provider, the plugin returns no files."""
        self.use_provider(InMemoryProvider(ready=False))
        with self.assertLogs(LOGGER, level="WARNING"):
            self.assertEqual(self.call({}), [])

    def test_not_ready(self):
        """A plugin that is not ready raises."""
        plugin = self.load()
        with mock.patch.object(FileLibraryPlugin, "ready", new_callable=mock.PropertyMock, return_value=False):
            with self.assertRaises(SmarterFileLibraryPluginError):
                plugin.tool_call_fetch_plugin_response({})
            self.assertIsNone(plugin.custom_tool)
            self.assertIsNone(plugin.to_json())

    # =========================================================================
    # links and downloads
    # =========================================================================
    def test_file_link(self):
        """A link's token round-trips, and nobody can make one without Smarter's key."""
        link = FileLink(plugin_id=42, key="slides/week-1.pdf", chat_session_id=7)
        read = FileLink.from_token(link.token())
        self.assertEqual((read.plugin_id, read.key, read.chat_session_id), (42, "slides/week-1.pdf", 7))
        self.assertIsNone(FileLink.from_token(FileLink(42, "a.pdf", None).token()).chat_session_id)
        self.assertIn("/files/", link.url())
        tampered = link.token()[:-2] + "xx"
        for token in (
            tampered,
            signing.dumps({"p": 42, "k": "a.pdf", "s": 7}, salt="another salt"),
            signing.dumps(["not", "a", "link"], salt=LINK_SALT),
            signing.dumps({"p": "42", "k": "a.pdf", "s": 7}, salt=LINK_SALT),
            signing.dumps({"p": 42, "k": 1, "s": 7}, salt=LINK_SALT),
            signing.dumps({"p": 42, "k": "a.pdf", "s": "7"}, salt=LINK_SALT),
        ):
            with self.assertRaises(signing.BadSignature, msg=token):
                FileLink.from_token(token)

    def test_file_link_expires(self):
        """A link stops working seven days after it was made."""
        token = FileLink(42, "a.pdf", 7).token()
        eight_days = (datetime.now() + timedelta(days=8)).timestamp()
        with mock.patch("django.core.signing.time.time", return_value=eight_days):
            with self.assertRaises(signing.SignatureExpired):
                FileLink.from_token(token)

    def test_download_url_from_s3(self):
        """Without CloudFront, a file opens from an S3 url that works for a few minutes, shown in the browser."""
        url = self.load().download_url("slides/week-1.pdf")
        self.assertTrue(url.startswith("https://remote-storage.memory.example/acme-course-files/slides/week-1.pdf"))
        self.assertIn(f"expires_in={DOWNLOAD_SECONDS}", url)
        self.assertIn("disposition=inline", url)
        self.assertIn("filename=week-1.pdf", url)

    def test_download_url_from_cloudfront(self):
        """With CloudFront, a file opens from a url that the operator's private key signs."""
        secret = secret_factory(user_profile=self.user_profile, name=CLOUDFRONT_KEY_SECRET, value=CLOUDFRONT_KEY)
        self.addCleanup(secret.delete)
        s3 = copy.deepcopy(self.file_library_yaml["spec"]["fileLibraryData"]["source"])
        s3["s3"]["cloudfront"] = {
            "domain": "files.example.com",
            "keyPairId": "K2JCJMDEHXQW5F",
            "privateKey": CLOUDFRONT_KEY_SECRET,
        }
        plugin = self.new_plugin("test_file_library_cloudfront", source=s3)
        cdn = plugin.cdn()
        assert cdn is not None
        self.assertEqual(cdn.private_key.get_secret_value(), CLOUDFRONT_KEY)
        self.assertNotIn(CLOUDFRONT_KEY, repr(cdn))
        url = plugin.download_url("slides/week-1.pdf")
        self.assertTrue(url.startswith("https://files.example.com/slides/week-1.pdf"))
        self.assertIn("key_pair_id=K2JCJMDEHXQW5F", url)

    def test_cloudfront_without_its_key(self):
        """A distribution whose key's Secret is missing can't sign urls."""
        s3 = copy.deepcopy(self.file_library_yaml["spec"]["fileLibraryData"]["source"])
        s3["s3"]["cloudfront"] = {
            "domain": "files.example.com",
            "keyPairId": "K2JCJMDEHXQW5F",
            "privateKey": "no_such_secret",
        }
        plugin = self.new_plugin("test_file_library_cloudfront_no_key", source=s3)
        with self.assertRaises(SmarterFileLibraryPluginError):
            plugin.download_url("slides/week-1.pdf")
        self.assertIsNone(self.load().cdn())

    # =========================================================================
    # request lifecycle signals
    # =========================================================================
    def test_lifecycle(self):
        """Test the signals of a tool call: started, authenticated, responded, completed."""
        plugin = self.load()
        with capture_request_signals(FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS) as received:
            files = self.call({"match": "week"}, plugin=plugin)
        self.assertEqual(roles(received), ["started", "authenticated", "responded", "completed"])
        started, authenticated, responded, completed = (kwargs for _, kwargs in received)
        self.assertIs(started["plugin"], plugin)
        self.assertEqual(authenticated["provider"], "s3")
        self.assertEqual(responded["response"], files)
        self.assertEqual(responded["query"], "week")
        self.assertFalse(responded["cached"])
        self.assertTrue(completed["success"])

    def test_lifecycle_cached(self):
        """A cached listing responds as cached, without authenticating."""
        self.call({})
        with capture_request_signals(FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS) as received:
            self.call({})
        self.assertEqual(roles(received), ["started", "responded", "completed"])
        self.assertTrue(received[1][1]["cached"])

    def test_lifecycle_access_denied(self):
        """A role that can't be assumed sends authentication_failed, failed and completed."""
        self.storage.fail = "AccessDenied"
        with self.assertLogs(LOGGER, level="WARNING"):
            with capture_request_signals(FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS) as received:
                self.call({})
        self.assertEqual(roles(received), ["started", "authentication_failed", "failed", "completed"])
        self.assertIn("AccessDenied", received[1][1]["error"])
        self.assertFalse(received[3][1]["success"])

    def test_lifecycle_not_ready(self):
        """A plugin that is not ready raises, after sending failed and completed."""
        plugin = self.load()
        with mock.patch.object(FileLibraryPlugin, "ready", new_callable=mock.PropertyMock, return_value=False):
            with capture_request_signals(FILE_LIBRARY_PLUGIN_REQUEST_SIGNALS) as received:
                with self.assertRaises(SmarterFileLibraryPluginError):
                    plugin.tool_call_fetch_plugin_response({})
        self.assertEqual(roles(received), ["started", "failed", "completed"])

    # =========================================================================
    # the platform's own bucket
    # =========================================================================
    def new_platform_plugin(self, name: str) -> FileLibraryPlugin:
        """Create a throwaway plugin of the platform's bucket, with Stackademy's files beside the bucket's others."""
        plugin = self.new_plugin(name, source=PLATFORM_SOURCE, filters={"extensions": ["pdf"]})
        plugin_data = plugin.plugin_data
        assert plugin_data is not None
        for key in PLATFORM_FILES:
            self.storage.add_file(plugin_data.remote_bucket, key, last_modified=day(1))
        return plugin

    def test_platform_plugin(self):
        """A plugin of the platform's bucket reads its folder with the platform's own credentials, and nothing else."""
        plugin = self.new_platform_plugin("test_file_library_platform")
        plugin_data = plugin.plugin_data
        assert plugin_data is not None
        self.assertTrue(plugin_data.uses_platform_bucket)
        self.assertEqual((plugin_data.bucket, plugin_data.region, plugin_data.role_arn), ("", "", ""))
        bucket = plugin_data.remote_bucket
        self.assertEqual(bucket.name, smarter_settings.aws_s3_bucket_name)
        self.assertEqual(bucket.region, smarter_settings.aws_region)
        self.assertIsNone(bucket.role_arn)
        roles_before = len(self.storage.assumed_roles)
        files = self.call({}, plugin=plugin)
        self.assertEqual(
            sorted(self.names(files)), ["CS101-introduction-to-computer-science.pdf", "CS301-machine-learning.pdf"]
        )
        self.assertEqual(len(self.storage.assumed_roles), roles_before)
        self.assertFalse(plugin_data.permits("slides/week-1.pdf"))
        self.assertFalse(plugin_data.permits(f"{PLATFORM_FILES_PREFIX}handouts/sql-cheat-sheet.pdf"))
        self.assertEqual(plugin_data.listing_failure_help, "")
        self.assertIn("IAM role", self.load().plugin_data.listing_failure_help)  # type: ignore[union-attr]

    def test_platform_plugin_manifest_round_trip(self):
        """A plugin of the platform's bucket describes itself with its platform source alone."""
        plugin = self.new_platform_plugin("test_file_library_platform_round_trip")
        reloaded = FileLibraryPlugin(plugin_id=plugin.id, user_profile=self.user_profile)
        source = reloaded.manifest.spec.fileLibraryData.source  # type: ignore[union-attr]
        self.assertIsNone(source.s3)
        assert source.platform is not None
        self.assertEqual(source.platform.prefix, f"{PLATFORM_FILES_PREFIX}syllabi/")
        serialized = PluginFileLibrarySerializer(reloaded.plugin_data).data
        self.assertEqual(serialized["source"], FileLibrarySourceType.PLATFORM.value)

    def test_platform_plugin_is_confined(self):
        """A plugin of the platform's bucket refuses a folder outside stackademy/, and the operator's settings."""
        plugin = self.new_platform_plugin("test_file_library_platform_confined")
        plugin_data = plugin.plugin_data
        assert plugin_data is not None
        plugin_data.validate()
        for field, value in (
            ("prefix", "static/"),
            ("bucket", "acme-course-files"),
            ("region", "us-east-1"),
            ("role_arn", "arn:aws:iam::111122223333:role/r"),
            ("cloudfront_domain", "files.example.com"),
            ("source", "dropbox"),
        ):
            data = copy.copy(plugin_data)
            setattr(data, field, value)
            with self.assertRaises(SmarterValueError, msg=field):
                data.validate()
        # a row changed outside the manifest, e.g. by an update query, still can't read the rest of the bucket.
        PluginDataFileLibrary.objects.filter(pk=plugin_data.pk).update(prefix="static/")
        tampered = PluginDataFileLibrary.objects.get(pk=plugin_data.pk)
        with self.assertRaises(SmarterValueError):
            tampered.remote_bucket  # pylint: disable=pointless-statement

    # =========================================================================
    # cloud drives: the manifest's sources and the model's fields. The drives themselves are tested in
    # plugin/drives/tests.
    # =========================================================================
    def test_drive_sources_spec(self):
        """Each drive's source validates its folder, ids and Secrets, and a manifest has exactly one source."""
        dropbox = FileLibraryDropboxSource(folder="Course/Slides/", clientId="app-key", clientSecret="client_secret")
        self.assertEqual(dropbox.folder, "/Course/Slides")
        self.assertEqual(FileLibraryDropboxSource(clientId="k", clientSecret="s").folder, "")
        for folder in ("/Course/../Other", "a//b", "./a"):
            with self.assertRaises((ValidationError, SAMValidationError), msg=folder):
                FileLibraryDropboxSource(folder=folder, clientId="k", clientSecret="s")
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibraryDropboxSource(folder="/a", clientId="not a client id", clientSecret="s")
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibraryDropboxSource(folder="/a", clientId="k", clientSecret="not a {name}")
        one_drive = FileLibraryOneDriveSource(itemId="01ABC!1", clientId="k", clientSecret="s")
        self.assertEqual(one_drive.tenant, "common")
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibraryOneDriveSource(folder="/a", itemId="01ABC", clientId="k", clientSecret="s")
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibraryOneDriveSource(folder="/a", tenant="not a tenant!", clientId="k", clientSecret="s")
        google = FileLibraryGoogleDriveSource(folderId="1AbCdEfGhIjKlMn", serviceAccountKey="google_key")
        self.assertEqual(FileLibrarySource(googleDrive=google).source_type, FileLibrarySourceType.GOOGLE_DRIVE.value)
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibraryGoogleDriveSource(folderId="x' or 'a", serviceAccountKey="google_key")
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibrarySource(dropbox=dropbox, googleDrive=google)
        with self.assertRaises((ValidationError, SAMValidationError)):
            FileLibrarySource()

    def test_drive_model_validate(self):
        """A drive's row refuses a bucket's fields, and the fields of another drive."""
        rows = {
            FileLibrarySourceType.DROPBOX.value: {
                "folder": "/a",
                "oauth_client_id": "k",
                "oauth_client_secret_secret_name": "s",
            },
            FileLibrarySourceType.ONE_DRIVE.value: {
                "folder": "/a",
                "tenant": "common",
                "oauth_client_id": "k",
                "oauth_client_secret_secret_name": "s",
            },
            FileLibrarySourceType.GOOGLE_DRIVE.value: {
                "folder": "1AbCdEfGhIjKlMn",
                "service_account_key_secret_name": "google_key",
            },
        }
        for source, fields in rows.items():
            plugin_data = PluginDataFileLibrary(plugin=self.file_library_plugin.plugin_meta, source=source, **fields)
            plugin_data.validate()
            self.assertTrue(plugin_data.uses_drive)
            for field, value in (("bucket", "acme"), ("prefix", "slides/"), ("item_id", "x"), ("drive_id", "y")):
                if source == FileLibrarySourceType.ONE_DRIVE.value and field in ("item_id", "drive_id"):
                    continue
                data = copy.copy(plugin_data)
                setattr(data, field, value)
                with self.assertRaises(SmarterValueError, msg=f"{source} {field}"):
                    data.validate()
        one_drive = PluginDataFileLibrary(
            plugin=self.file_library_plugin.plugin_meta,
            source=FileLibrarySourceType.ONE_DRIVE.value,
            folder="/a",
            item_id="01ABC",
            tenant="common",
            oauth_client_id="k",
            oauth_client_secret_secret_name="s",
        )
        with self.assertRaises(SmarterValueError):
            one_drive.validate()

    def test_drive_model_properties(self):
        """The bucket's plugin uses no drive, needs no authorization, and isn't streamed."""
        plugin_data = self.load().plugin_data
        assert plugin_data is not None
        self.assertIsNone(plugin_data.drive_class)
        self.assertFalse(plugin_data.uses_drive)
        self.assertFalse(plugin_data.uses_oauth)
        self.assertFalse(plugin_data.streams_files)
        self.assertIsNone(plugin_data.authorized)
        self.assertFalse(plugin_data.oauth_app_changed())

    def test_permits_the_drive_content_type(self):
        """A content-type filter reads the type that the storage reports, when it reports one."""
        plugin_data = PluginDataFileLibrary(content_types=["application/pdf"], prefix="")
        self.assertTrue(plugin_data.permits("Week 2", "application/pdf"))
        self.assertFalse(plugin_data.permits("Week 2.pdf", "image/png"))
        self.assertTrue(plugin_data.permits("Week 2.pdf"))

    def test_serializer_has_no_credentials(self):
        """The serializer names the drive's Secrets, and never holds a token."""
        fields = PluginFileLibrarySerializer.Meta.fields
        for field in ("folder", "drive_id", "item_id", "tenant", "oauth_client_id", "service_account_key_secret_name"):
            self.assertIn(field, fields)
        self.assertNotIn("oauth_access_token", fields)
        self.assertNotIn("oauth_refresh_token", fields)
