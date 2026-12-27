# pylint: disable=wrong-import-position
"""Test SAMStaticPluginBroker."""

import os
from unittest.mock import PropertyMock, patch

from django.http import HttpRequest
from pydantic_core import ValidationError
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.llmtool.manifest.brokers.static_plugin import (
    SAMStaticPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.spec import (
    SAMPluginStaticSpec,
)
from smarter.apps.backoffice.llmtool.models import PluginDataStatic, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.static import StaticPlugin
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotImplementedError,
    SAMBrokerPermissionError,
)

from .base_classes.edge_cases import PluginBrokerEdgeCasesMixin

logger = logging.getSmarterLogger(__name__)


class TestSmarterStaticPluginBroker(PluginBrokerEdgeCasesMixin, TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMStaticPluginBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    plugin_class = StaticPlugin
    broker_module = "smarter.apps.backoffice.llmtool.manifest.brokers.static_plugin"
    spec_kind = "static"

    def setUp(self):
        super().setUp()
        self._broker_class = SAMStaticPluginBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("static-plugin.yaml")

    @property
    def ready(self) -> bool:
        if not super().ready:
            return False
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        return True

    @property
    def SAMBrokerClass(self) -> type[SAMStaticPluginBroker]:
        return SAMStaticPluginBroker

    @property
    def broker(self) -> SAMStaticPluginBroker:
        return super().broker  # type: ignore

    def test_setup(self):
        """
        Test that the test setup is correct.

        1. ready property is True.
        2. non_admin_user_profile is initialized.
        3. manifest_data is an instance of SmarterDictType with valid json_data and yaml_data.
        4. request is an instance of HttpRequest.
        5. broker is an instance of SAMStaticPluginBroker.
        """
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMStaticPluginBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMStaticPluginBroker)
        logger.info("SAMStaticPluginBroker initialized successfully for testing.")

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """Test that any property of any Pydantic broker model are immutable."""
        # each assignment below is to a read-only property or a frozen model's field, which mypy refuses.
        # The test checks that it fails at runtime too.
        with self.assertRaises(AttributeError):
            self.broker.kind = "NewKind"  # type: ignore[misc]
        manifest = self.broker.manifest
        assert manifest is not None
        with self.assertRaises(ValidationError):
            manifest.metadata.name = "NewManifestName"  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            manifest.metadata.annotations = []  # type: ignore[misc,assignment]
        with self.assertRaises(ValidationError):
            manifest.metadata.tags = []  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            manifest.spec.prompt.maxTokens = 2048  # type: ignore[misc]

    def test_ready(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """Test that the SAMStaticPlugin model can be initialized from the manifest data."""
        manifest_metadata = self.manifest_data["metadata"]
        manifest_spec = self.manifest_data["spec"]
        assert manifest_metadata is not None
        assert manifest_spec is not None
        metadata = {**manifest_metadata}
        logger.info("loading manifest spec: %s", manifest_spec)
        SAMStaticPlugin(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMPluginCommonMetadata(**metadata),
            spec=SAMPluginStaticSpec(**manifest_spec),
        )

    def test_broker_initialization(self):
        """
        Test that the SAMStaticPluginBroker can be initialized from the request and its manifest data.

        1. broker is an instance of SAMStaticPluginBroker.
        2. broker.kind is "StaticPlugin".
        3. broker.ORMModelClass is SAMStaticPlugin.
        """
        broker: SAMStaticPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMStaticPluginBroker)
        self.assertEqual(broker.kind, "StaticPlugin")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "PluginDataStatic")

    def test_initialization_from_class(self):
        """Test that the SAMStaticPluginBroker can be initialized from SAMBrokerClass."""
        broker: SAMStaticPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMStaticPluginBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that SAMStaticPluginBroker can serialize itself to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the SAMStaticPluginBroker can be initialized from a manifest."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMStaticPluginBroker)

    def test_manifest_model_initialization(self):
        """Test that the SAMStaticPlugin can be initialized from a json dump of the manifest model."""
        manifest = self.broker.manifest
        assert manifest is not None
        static_plugin = SAMStaticPlugin(**manifest.model_dump())
        self.assertIsInstance(static_plugin, SAMStaticPlugin)

    def test_formatted_class_name(self):
        """Test that the formatted_class_name property returns the correct value."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMStaticPluginBroker", name)

    def test_kind_property(self):
        """Test that the kind property returns "StaticPlugin"."""
        self.assertEqual(self.broker.kind, "StaticPlugin")

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMStaticPlugin instance."""
        try:
            manifest = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")
        self.assertIsInstance(manifest, SAMStaticPlugin)

    def test_django_orm_to_manifest_dict(self):
        """Test that we can convert the Django plugin spec ORM to a Pydantic manifest spec."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        manifest_dict = self.broker.plugin_static_spec_orm2pydantic()
        self.assertIsInstance(manifest_dict, SAMPluginStaticSpec)

    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """Test the get() method returns a valid manifest response."""
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """Test the apply() method returns a valid manifest response."""
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)
        manifest = self.broker.manifest
        plugin_meta = self.broker.plugin_meta
        plugin = self.broker.plugin
        assert manifest is not None
        assert plugin_meta is not None
        assert plugin is not None
        plugin_selector = plugin.plugin_selector
        plugin_prompt = plugin.plugin_prompt
        plugin_data = plugin.plugin_data
        assert plugin_selector is not None
        assert plugin_prompt is not None
        assert plugin_data is not None

        # self.broker.manifest.metadata.tags is a list of strings.
        # verify that account.tags (TaggableManager) contains the same tags.
        manifest_tags = set(manifest.metadata.tags or [])
        django_orm_tags = None
        if isinstance(plugin_meta.tags, (TaggableManager, _TaggableManager)):
            django_orm_tags = set(plugin_meta.tags_list) if plugin_meta.tags else set()
        elif isinstance(plugin_meta.tags, set):
            django_orm_tags = plugin_meta.tags
        elif isinstance(plugin_meta.tags, list):
            django_orm_tags = set(plugin_meta.tags)
        else:
            self.fail(f"plugin_meta.tags is of unexpected type: {type(plugin_meta.tags)}")
        self.assertEqual(manifest_tags, django_orm_tags)

        # self.broker.manifest.metadata.annotations is a map of keys to string values.
        # verify that plugin.annotations holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_annotations = sort_annotations(manifest.metadata.annotations or [])
        plugin_annotations = sort_annotations(plugin_meta.annotations or [])
        self.assertEqual(
            manifest_annotations,
            plugin_annotations,
            f"Plugin annotations do not match manifest annotations. manifest: {manifest_annotations}, plugin: {plugin_annotations}",
        )

        self.assertEqual(
            manifest.metadata.name,
            getattr(self.broker.plugin, "name", None),
            f"Plugin name does not match manifest name. manifest: {manifest.metadata.name}, plugin: {getattr(self.broker.plugin, 'name', None)}",
        )
        self.assertEqual(
            manifest.metadata.description or "",
            getattr(plugin.plugin_meta, "description", "") or "",
            f"Plugin description does not match manifest description. manifest: {manifest.metadata.description}, plugin: {getattr(plugin.plugin_meta , 'description', '')}",
        )
        self.assertEqual(
            manifest.metadata.version or "",
            getattr(plugin.plugin_meta, "version", "") or "",
            f"Plugin version does not match manifest version. manifest: {manifest.metadata.version}, plugin: {getattr(plugin.plugin_meta, 'version', '')}",
        )

        # plugin spec fields
        self.assertEqual(manifest.spec.selector.directive, plugin_selector.directive)
        self.assertEqual(manifest.spec.selector.searchTerms, plugin_selector.search_terms)
        self.assertEqual(manifest.spec.prompt.provider, plugin_prompt.provider)
        self.assertEqual(manifest.spec.prompt.systemRole, plugin_prompt.system_role)
        self.assertEqual(manifest.spec.prompt.model, plugin_prompt.model)
        self.assertEqual(manifest.spec.prompt.temperature, plugin_prompt.temperature)
        self.assertEqual(manifest.spec.data.staticData, plugin_data.static_data)

    def test_plugin(self):
        """Test that the plugin property returns a StaticPlugin instance."""

        plugin = self.broker.plugin
        self.assertIsInstance(plugin, StaticPlugin)
        assert plugin is not None
        self.assertTrue(plugin.ready)

    def test_plugin_data(self):
        """Test that the plugin data matches the manifest spec."""
        plugin_data = self.broker.plugin_data
        self.assertIsInstance(plugin_data, PluginDataStatic)
        manifest = self.broker.manifest
        assert plugin_data is not None
        assert manifest is not None
        self.assertEqual(
            plugin_data.static_data or {},
            manifest.spec.data.staticData or {},
            "Plugin data staticData does not match manifest spec staticData.",
        )

    def test_describe(self):
        """Test the describe() method returns a valid manifest response."""
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())

    def test_plugin_data_orm2pydantic(self):
        """Test that the applied plugin's data converts to a camelCase dict."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = self.broker.plugin_data_orm2pydantic()
        self.assertIsInstance(data, dict)
        plugin_data = self.broker.plugin_data
        assert isinstance(data, dict)
        assert plugin_data is not None
        self.assertEqual(data.get("description"), plugin_data.description)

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

    def plugin_name(self) -> str:
        """Return the name of this test's plugin, and delete every plugin of that name after the test."""
        name = self.manifest_data["metadata"]["name"]
        PluginMeta.objects.filter(name=name).delete()
        self.addCleanup(PluginMeta.objects.filter(name=name).delete)
        return name

    def as_non_admin(self):
        """Return a context in which every broker acts for the user who doesn't administer the account."""
        return patch.multiple(
            SAMStaticPluginBroker,
            user=PropertyMock(return_value=self.non_admin_user),
            user_profile=PropertyMock(return_value=self.non_admin_user_profile),
        )

    def test_a_user_who_is_not_an_admin_may_apply_and_delete_their_own_plugin(self):
        """A user who doesn't administer the account applies, then deletes, their own plugin."""
        name = self.plugin_name()
        with self.as_non_admin():
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            response = broker.apply(self.request, **self.kwargs)
            self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
            plugin_meta = PluginMeta.objects.get(name=name)
            self.assertEqual(plugin_meta.user_profile, self.non_admin_user_profile)

            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            response = broker.delete(self.request, **self.kwargs)
            self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(PluginMeta.objects.filter(name=name).exists())

    def test_a_user_who_is_not_an_admin_cannot_change_another_users_plugin(self):
        """A user who doesn't administer the account can't apply or delete a plugin that someone else owns."""
        name = self.plugin_name()
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        PluginMeta.objects.filter(name=name).update(sharing="shared")
        with self.as_non_admin():
            for command in ("apply", "delete"):
                broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
                with self.subTest(command=command), self.assertRaises(SAMBrokerPermissionError):
                    getattr(broker, command)(self.request, **self.kwargs)
        plugin_meta = PluginMeta.objects.get(name=name)
        self.assertEqual(plugin_meta.user_profile, self.user_profile)

    def test_deploy(self):
        """Test that deploy() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """Test that undeploy() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """Test that prompt() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_logs_returns_ok(self):
        """Test that logs() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)
