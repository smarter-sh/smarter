# pylint: disable=wrong-import-position
"""
Test SAMImageSearchPluginBroker.

.. note::

    **Experimental.** The ImageSearchPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental.
"""

import os

from django.http import HttpRequest
from pydantic_core import ValidationError

from smarter.apps.backoffice.connection.tests.factories import secret_factory
from smarter.apps.backoffice.llmtool.manifest.brokers.image_search_plugin import (
    SAMImageSearchPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.model import (
    SAMImageSearchPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.spec import (
    SAMImageSearchPluginSpec,
)
from smarter.apps.backoffice.llmtool.models import PluginDataImageSearch, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.image_search import ImageSearchPlugin
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.tests.test_broker_base import TestSAMBrokerBaseClass

from .base_classes.edge_cases import PluginBrokerEdgeCasesMixin

logger = logging.getSmarterLogger(__name__)

API_KEY_SECRET = "test_brave_search_api_key"
"""The api key Secret named by ./data/image-search-plugin.yaml."""
API_KEY = "test-brave-api-key-value"


# pylint: disable=too-many-public-methods
class TestSmarterImageSearchPluginBroker(PluginBrokerEdgeCasesMixin, TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMImageSearchPluginBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    plugin_class = ImageSearchPlugin
    broker_module = "smarter.apps.backoffice.llmtool.manifest.brokers.image_search_plugin"
    spec_kind = "image_search"
    api_key_secret: Secret

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.api_key_secret = secret_factory(user_profile=cls.user_profile, name=API_KEY_SECRET, value=API_KEY)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.api_key_secret.delete()
        # pylint: disable=W0718
        except Exception:
            pass
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._broker_class = SAMImageSearchPluginBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("image-search-plugin.yaml")

    @property
    def ready(self) -> bool:
        if not super().ready:
            return False
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        return True

    @property
    def SAMBrokerClass(self) -> type[SAMImageSearchPluginBroker]:
        return SAMImageSearchPluginBroker

    @property
    def broker(self) -> SAMImageSearchPluginBroker:
        return super().broker  # type: ignore

    def test_setup(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)
        self.assertIsInstance(
            self.SAMBrokerClass(self.request, manifest=self.manifest_data), SAMImageSearchPluginBroker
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
            manifest.spec.imageSearchData.timeout = 1  # type: ignore[misc]

    def test_sam_broker_initialization(self):
        """Test that the SAMImageSearchPlugin model can be initialized from the manifest data."""
        manifest_metadata = self.manifest_data["metadata"]
        manifest_spec = self.manifest_data["spec"]
        assert manifest_metadata is not None
        assert manifest_spec is not None
        SAMImageSearchPlugin(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMPluginCommonMetadata(**manifest_metadata),
            spec=SAMImageSearchPluginSpec(**manifest_spec),
        )

    def test_broker_initialization(self):
        """Test the broker kind and model classes."""
        broker: SAMImageSearchPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertEqual(broker.kind, "ImageSearchPlugin")
        self.assertIs(broker.ORMModelClass, PluginDataImageSearch)
        self.assertIs(broker.SAMModelClass, SAMImageSearchPlugin)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that the broker can serialize itself to JSON."""
        self.assertIsInstance(json.loads(json.dumps(self.broker.to_json())), dict)

    def test_manifest_initialization(self):
        """Test that the broker can be initialized from a manifest."""
        self.assertIsInstance(self.SAMBrokerClass(self.request, self.broker.manifest), SAMImageSearchPluginBroker)

    def test_formatted_class_name(self):
        """Test the formatted class name."""
        self.assertIn("SAMImageSearchPluginBroker", self.broker.formatted_class_name)

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMImageSearchPlugin."""
        manifest = self.broker.manifest
        self.assertIsInstance(manifest, SAMImageSearchPlugin)
        self.assertEqual(manifest.spec.imageSearchData.apiKey, API_KEY_SECRET)  # type: ignore[union-attr]

    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_example_manifest(response))
        self.assertIsInstance(SAMImageSearchPlugin(**json.loads(response.content)["data"]), SAMImageSearchPlugin)

    def test_get(self):
        """Test the get() method returns a valid manifest response."""
        response = self.broker.get(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_get(response))

    def test_apply(self):
        """Test that apply() stores the configuration, with the api key Secret."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_apply(response))
        plugin = self.broker.plugin
        assert plugin is not None
        plugin_data = plugin.plugin_data
        self.assertIsInstance(plugin_data, PluginDataImageSearch)
        assert plugin_data is not None
        self.assertEqual(plugin_data.api_key_secret_name, API_KEY_SECRET)
        self.assertEqual(plugin_data.safesearch, "strict")
        self.assertEqual(plugin_data.allowed_domains, ["wikimedia.org"])

    def test_apply_then_describe(self):
        """Test that describe() renders an applied plugin, with the api key's Secret name, never its value."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = self.broker.manifest
        assert manifest is not None
        broker = self.SAMBrokerClass(self.request, name=manifest.metadata.name)
        spec = broker.plugin_image_search_spec_orm2pydantic()
        self.assertIsInstance(spec, SAMImageSearchPluginSpec)
        self.assertEqual(spec.imageSearchData.apiKey, API_KEY_SECRET)  # type: ignore[union-attr]

        response = self.broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        self.assertEqual(data["spec"]["imageSearchData"]["apiKey"], API_KEY_SECRET)
        self.assertNotIn(API_KEY, response.content.decode())

    def test_plugin(self):
        """Test that the plugin property returns a ready ImageSearchPlugin."""
        plugin = self.broker.plugin
        self.assertIsInstance(plugin, ImageSearchPlugin)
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
