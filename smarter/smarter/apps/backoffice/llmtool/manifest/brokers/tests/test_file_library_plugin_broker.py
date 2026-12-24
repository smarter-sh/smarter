"""
Test SAMFileLibraryPluginBroker.

The broker's module reads the platform's AWS account id from the infrastructure facade, for the plugin's status. The
tests replace the facade with the in-memory provider, whose account id is 000000000000, so no AWS account is reached.
"""

import os
from unittest import mock

from django.http import HttpRequest
from pydantic_core import ValidationError

from smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin import (
    SAMFileLibraryPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.model import (
    SAMFileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.file_library_plugin.spec import (
    SAMFileLibraryPluginSpec,
)
from smarter.apps.backoffice.llmtool.models import PluginDataFileLibrary, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.file.drives.tests.base_classes import (
    drive_manifest,
)
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.core.infrastructure.providers.memory import (
    ACCOUNT_ID,
    InMemoryProvider,
)
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json
from smarter.lib.manifest.broker import SAMBrokerNotImplementedError

from .base_classes.edge_cases import PluginBrokerEdgeCasesMixin

INFRASTRUCTURE = "smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin.infrastructure"
"""The infrastructure facade, as the broker's module imported it: the tests replace it with the in-memory provider."""
ROLE_ARN = "arn:aws:iam::111122223333:role/smarter-file-library"
"""The role named by ./data/file-library-plugin.yaml."""


# pylint: disable=too-many-public-methods
class TestSmarterFileLibraryPluginBroker(PluginBrokerEdgeCasesMixin, TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMFileLibraryPluginBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    plugin_class = FileLibraryPlugin
    broker_module = "smarter.apps.backoffice.llmtool.manifest.brokers.file_library_plugin"
    spec_kind = "file_library"

    def setUp(self):
        super().setUp()
        self._broker_class = SAMFileLibraryPluginBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("file-library-plugin.yaml")
        provider = InMemoryProvider()
        patcher = mock.patch(INFRASTRUCTURE, mock.MagicMock(provider=provider))
        patcher.start()
        self.addCleanup(patcher.stop)

    @property
    def ready(self) -> bool:
        if not super().ready:
            return False
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        return True

    @property
    def SAMBrokerClass(self) -> type[SAMFileLibraryPluginBroker]:
        return SAMFileLibraryPluginBroker

    @property
    def broker(self) -> SAMFileLibraryPluginBroker:
        return super().broker  # type: ignore

    def test_setup(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)
        self.assertIsInstance(
            self.SAMBrokerClass(self.request, manifest=self.manifest_data), SAMFileLibraryPluginBroker
        )

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """Test that the Pydantic manifest models are immutable."""
        # each assignment below is to a read-only property or a frozen model's field, which mypy refuses.
        # The test checks that it fails at runtime too.
        with self.assertRaises(AttributeError):
            self.broker.kind = "NewKind"  # type: ignore[misc]
        manifest = self.broker.manifest
        assert manifest is not None
        with self.assertRaises(ValidationError):
            manifest.metadata.name = "NewManifestName"  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            manifest.spec.fileLibraryData.limit = 1  # type: ignore[misc]

    def test_sam_broker_initialization(self):
        """Test that the SAMFileLibraryPlugin model can be initialized from the manifest data."""
        manifest_metadata = self.manifest_data["metadata"]
        manifest_spec = self.manifest_data["spec"]
        assert manifest_metadata is not None
        assert manifest_spec is not None
        SAMFileLibraryPlugin(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMPluginCommonMetadata(**manifest_metadata),
            spec=SAMFileLibraryPluginSpec(**manifest_spec),
        )

    def test_broker_initialization(self):
        """Test the broker kind and model classes."""
        broker: SAMFileLibraryPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertEqual(broker.kind, "FileLibraryPlugin")
        self.assertIs(broker.ORMModelClass, PluginDataFileLibrary)
        self.assertIs(broker.SAMModelClass, SAMFileLibraryPlugin)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that the broker can serialize itself to JSON."""
        self.assertIsInstance(json.loads(json.dumps(self.broker.to_json())), dict)

    def test_manifest_initialization(self):
        """Test that the broker can be initialized from a manifest."""
        self.assertIsInstance(self.SAMBrokerClass(self.request, self.broker.manifest), SAMFileLibraryPluginBroker)

    def test_formatted_class_name(self):
        """Test the formatted class name."""
        self.assertIn("SAMFileLibraryPluginBroker", self.broker.formatted_class_name)

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMFileLibraryPlugin."""
        manifest = self.broker.manifest
        self.assertIsInstance(manifest, SAMFileLibraryPlugin)
        self.assertEqual(manifest.spec.fileLibraryData.source.s3.roleArn, ROLE_ARN)  # type: ignore[union-attr]

    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_example_manifest(response))
        self.assertIsInstance(SAMFileLibraryPlugin(**json.loads(response.content)["data"]), SAMFileLibraryPlugin)

    def test_get(self):
        """Test the get() method returns a valid manifest response."""
        response = self.broker.get(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_get(response))

    def test_apply(self):
        """Test that apply() stores the configuration, with an external id that Smarter generated."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_apply(response))
        plugin = self.broker.plugin
        assert plugin is not None
        plugin_data = plugin.plugin_data
        self.assertIsInstance(plugin_data, PluginDataFileLibrary)
        assert plugin_data is not None
        self.assertEqual(plugin_data.role_arn, ROLE_ARN)
        self.assertEqual(plugin_data.prefix, "slides/")
        self.assertEqual(plugin_data.extensions, ["pdf", "png"])
        self.assertTrue(plugin_data.external_id.startswith("smarter-"))

    def test_apply_twice_keeps_the_external_id(self):
        """Applying the manifest again changes nothing, and keeps the external id that the operator's role trusts."""
        self.broker.apply(self.request, **self.kwargs)
        plugin = self.broker.plugin
        assert plugin is not None
        external_id = PluginDataFileLibrary.objects.get(plugin_id=plugin.id).external_id
        broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertEqual(PluginDataFileLibrary.objects.get(plugin_id=plugin.id).external_id, external_id)

    def test_apply_then_describe(self):
        """Test that describe() renders an applied plugin, with what the operator's role must trust."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = self.broker.manifest
        assert manifest is not None
        broker = self.SAMBrokerClass(self.request, name=manifest.metadata.name)
        spec = broker.plugin_file_library_spec_orm2pydantic()
        self.assertIsInstance(spec, SAMFileLibraryPluginSpec)
        self.assertEqual(spec.fileLibraryData.source.s3.bucket, "acme-course-files")  # type: ignore[union-attr]

        # the cli's describe builds its broker by name, so the manifest comes from the database, with its status.
        response = broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        self.assertEqual(data["spec"]["fileLibraryData"]["source"]["s3"]["roleArn"], ROLE_ARN)
        plugin = self.broker.plugin
        assert plugin is not None
        external_id = PluginDataFileLibrary.objects.get(plugin_id=plugin.id).external_id
        self.assertEqual(data["status"]["externalId"], external_id)
        self.assertEqual(data["status"]["platformAccountId"], ACCOUNT_ID)
        # the manifest that describe() returns can be applied again.
        self.assertIsInstance(SAMFileLibraryPlugin(**data), SAMFileLibraryPlugin)

    def test_status_without_aws(self):
        """Without AWS credentials, the status has no platform account id."""
        self.broker.apply(self.request, **self.kwargs)
        with mock.patch(INFRASTRUCTURE, mock.MagicMock(provider=InMemoryProvider(ready=False))):
            status = self.broker.plugin_status_pydantic()
        assert status is not None
        self.assertIsNone(status.platformAccountId)
        self.assertIsNotNone(status.externalId)

    def apply_drive_manifest(self, filename: str, name: str) -> SAMFileLibraryPluginBroker:
        """Apply one of the drives' test manifests, and return a broker of the plugin, built by its name."""
        data = drive_manifest(filename)
        data["metadata"]["name"] = f"{name}_{self.hash_suffix}"
        broker = self.SAMBrokerClass(self.request, manifest=data)
        broker.apply(self.request, **self.kwargs)
        self.addCleanup(PluginMeta.objects.filter(name=data["metadata"]["name"]).delete)
        described = self.SAMBrokerClass(self.request, name=data["metadata"]["name"])
        return described

    def test_dropbox_status_and_round_trip(self):
        """A Dropbox plugin's status says it isn't authorized, how to authorize it, and the redirect url."""
        broker = self.apply_drive_manifest("dropbox-plugin.yaml", "test_broker_dropbox")
        response = broker.describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        status = data["status"]
        self.assertFalse(status["authorized"])
        plugin_meta = broker.plugin_meta
        assert plugin_meta is not None
        self.assertIn(f"/llm-tools/plugins/{plugin_meta.hashed_id}/authorize/", status["authorizeUrl"])
        self.assertTrue(status["redirectUrl"].endswith("/llm-tools/oauth/callback/"))
        self.assertIsNone(status["externalId"])
        self.assertIsNone(status["platformAccountId"])
        self.assertIsNone(status["serviceAccountEmail"])
        dropbox = data["spec"]["fileLibraryData"]["source"]["dropbox"]
        self.assertEqual(dropbox["folder"], "/Course/Slides")
        self.assertEqual(dropbox["clientId"], "test-dropbox-app-key")
        self.assertEqual(dropbox["clientSecret"], "test_file_library_oauth_client_secret")
        self.assertIsInstance(SAMFileLibraryPlugin(**data), SAMFileLibraryPlugin)

    def test_google_drive_status_and_round_trip(self):
        """A Google Drive plugin's status has no authorization; its email is unknown until its key's Secret exists."""
        broker = self.apply_drive_manifest("google-drive-plugin.yaml", "test_broker_google_drive")
        response = broker.describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        status = data["status"]
        self.assertIsNone(status["authorized"])
        self.assertIsNone(status["authorizeUrl"])
        self.assertIsNone(status["serviceAccountEmail"])
        google_drive = data["spec"]["fileLibraryData"]["source"]["googleDrive"]
        self.assertEqual(google_drive["folderId"], "1AbCdEfGhIjKlMnOpQrStUvWxYz")
        self.assertIsInstance(SAMFileLibraryPlugin(**data), SAMFileLibraryPlugin)

    def test_onedrive_round_trip(self):
        """A OneDrive plugin describes its folder, its OAuth app and its tenant."""
        broker = self.apply_drive_manifest("onedrive-plugin.yaml", "test_broker_onedrive")
        response = broker.describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        one_drive = data["spec"]["fileLibraryData"]["source"]["oneDrive"]
        self.assertEqual(one_drive["folder"], "/Course/Slides")
        self.assertEqual(one_drive["tenant"], "common")
        self.assertIsInstance(SAMFileLibraryPlugin(**data), SAMFileLibraryPlugin)

    def test_plugin(self):
        """Test that the plugin property returns a ready FileLibraryPlugin."""
        plugin = self.broker.plugin
        self.assertIsInstance(plugin, FileLibraryPlugin)
        assert plugin is not None
        self.assertTrue(plugin.ready)

    def test_describe(self):
        """Test the describe() method returns a valid manifest response."""
        response = self.broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))

    def test_delete(self):
        """Test that delete() removes an applied plugin."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        manifest = self.broker.manifest
        assert manifest is not None
        name = manifest.metadata.name
        broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        response = broker.delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(PluginMeta.objects.filter(user_profile=self.user_profile, name=name).exists())

    def test_deploy(self):
        """Test that deploy() is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """Test that undeploy() is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """Test that prompt() is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_logs(self):
        """Test that logs() is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)
