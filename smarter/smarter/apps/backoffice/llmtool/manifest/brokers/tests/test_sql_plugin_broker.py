# pylint: disable=wrong-import-position
"""Test SAMSqlPluginBroker."""

import copy
import os
from http import HTTPStatus
from typing import List

from django.http import HttpRequest
from pydantic_core import ValidationError
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.api.v1.cli.views.base import http_status_for_exception
from smarter.apps.backoffice.llmtool.manifest.brokers.sql_plugin import (
    SAMSqlPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.models.common import Parameter, TestValue
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.spec import (
    SAMSqlPluginSpec,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginDataSql,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.plugin.database import SqlPlugin
from smarter.apps.backoffice.llmtool.signals import plugin_updated
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.unittest.narrowing import json_object

from .base_classes.edge_cases import PluginBrokerEdgeCasesMixin
from .base_classes.plugin_base import TestSmarterPluginBrokerBase

logger = logging.getSmarterLogger(__name__)


class TestSmarterSqlPluginBroker(PluginBrokerEdgeCasesMixin, TestSmarterPluginBrokerBase):
    """
    Test the Smarter SAMSqlPluginBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    plugin_class = SqlPlugin
    broker_module = "smarter.apps.backoffice.llmtool.manifest.brokers.sql_plugin"
    apply_builds_plugin = True
    orm_spec_method = "plugin_sql_spec_orm2pydantic"

    @classmethod
    def setUpClass(cls):
        """Class-level setup."""
        super().setUpClass()
        logger.debug("called.")

    @classmethod
    def tearDownClass(cls):
        """Class-level teardown."""
        logger.debug("called.")
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._broker_class = SAMSqlPluginBroker
        self._manifest_filespec = self.get_data_full_filepath("sql-plugin.yaml")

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
    def SAMBrokerClass(self) -> type[SAMSqlPluginBroker]:
        return SAMSqlPluginBroker

    @property
    def broker(self) -> SAMSqlPluginBroker:
        return super().broker  # type: ignore

    def test_setup(self):
        """
        Test that the test setup is correct.

        1. ready property is True.
        2. non_admin_user_profile is initialized.
        3. manifest_data is an instance of SmarterDictType with valid json_data and yaml_data.
        4. request is an instance of HttpRequest.
        5. broker is an instance of SAMSqlPluginBroker.
        """
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSqlPluginBroker)
        logger.debug("SAMSqlPluginBroker initialized successfully for testing.")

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
        """Test that the SAMSqlPlugin model can be initialized from the manifest data."""
        manifest_metadata = self.manifest_data["metadata"]
        manifest_spec = self.manifest_data["spec"]
        assert manifest_metadata is not None
        assert manifest_spec is not None
        metadata = {**manifest_metadata}
        logger.debug("loading manifest spec: %s", manifest_spec)
        SAMSqlPlugin(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMPluginCommonMetadata(**metadata),
            spec=SAMSqlPluginSpec(**manifest_spec),
        )

    def test_broker_initialization(self):
        """
        Test that the SAMSqlPluginBroker can be initialized from the request and its manifest data.

        1. broker is an instance of SAMSqlPluginBroker.
        2. broker.kind is "SqlPlugin".
        3. broker.ORMModelClass is SAMSqlPlugin.
        """
        broker: SAMSqlPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSqlPluginBroker)
        self.assertEqual(broker.kind, "SqlPlugin")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "PluginDataSql")

    def test_initialization_from_class(self):
        """Test that the SAMSqlPluginBroker can be initialized from SAMBrokerClass."""
        broker: SAMSqlPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSqlPluginBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that SAMSqlPluginBroker can serialize itself to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the SAMSqlPluginBroker can be initialized from a manifest."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSqlPluginBroker)

    def test_manifest_model_initialization(self):
        """Test that the SAMSqlPlugin can be initialized from a json dump of the manifest model."""
        manifest = self.broker.manifest
        assert manifest is not None
        sql_plugin = SAMSqlPlugin(**manifest.model_dump())
        self.assertIsInstance(sql_plugin, SAMSqlPlugin)

    def test_formatted_class_name(self):
        """Test that the formatted_class_name property returns the correct value."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMSqlPluginBroker", name)

    def test_kind_property(self):
        """Test that the kind property returns "SqlPlugin"."""
        self.assertEqual(self.broker.kind, "SqlPlugin")

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMSqlPlugin instance."""
        try:
            manifest = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")
        self.assertIsInstance(manifest, SAMSqlPlugin)

    def test_django_orm_to_manifest_dict(self):
        """Test that we can convert the Django plugin spec ORM to a Pydantic manifest spec."""
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)

        manifest_dict = self.broker.plugin_sql_spec_orm2pydantic()
        self.assertIsInstance(manifest_dict, SAMSqlPluginSpec)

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
        assert plugin_selector is not None
        assert plugin_prompt is not None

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

    def test_apply_missing_connection_is_not_found(self):
        """
        Test that a spec.connection that doesn't exist is the manifest's mistake: 404, and nothing is written.

        Apply() used to answer it with 500, "This is a bug" (#1187).
        """
        manifest = self.broker.manifest
        assert manifest is not None
        data = manifest.model_dump()
        name = "sql_test_missing_connection"
        data["metadata"]["name"] = name
        data["spec"]["connection"] = "no_such_connection"
        self.addCleanup(PluginMeta.objects.filter(user_profile=self.user_profile, name=name).delete)
        broker = self.SAMBrokerClass(self.request, SAMSqlPlugin(**data))
        with self.assertRaises(SAMBrokerNotFoundError) as context:
            broker.apply(self.request, **self.kwargs)
        self.assertIn("spec.connection: SqlConnection no_such_connection not found", str(context.exception))
        status = http_status_for_exception(context.exception)
        self.assertEqual(status, HTTPStatus.NOT_FOUND)
        plugin_exists = PluginMeta.objects.filter(user_profile=self.user_profile, name=name).exists()
        self.assertFalse(plugin_exists)

    def test_apply_updates_the_prompt_and_selector_of_an_existing_plugin(self):
        """
        Test that applying a changed manifest to an existing plugin saves its new prompt and selector.

        A plugin used to be saved three times by one apply, and the last save, after the plugin
        was reinitialized, read the PluginPrompt and PluginSelector from a cache that held them
        as they were before the apply, and wrote them back over the rows.
        """
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))

        manifest = json.loads(json.dumps(self.manifest_data))
        manifest["spec"]["prompt"]["model"] = "gpt-4.1-mini"
        manifest["spec"]["prompt"]["temperature"] = 0.25
        manifest["spec"]["selector"] = {"directive": "search_terms", "searchTerms": ["courses"]}
        broker = self.SAMBrokerClass(request=self.request, manifest=parse_manifest(json.dumps(manifest)))
        response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))

        plugin_meta = PluginMeta.objects.get(name=manifest["metadata"]["name"], user_profile=self.user_profile)
        prompt = PluginPrompt.objects.get(plugin=plugin_meta)
        self.assertEqual(prompt.model, "gpt-4.1-mini")
        self.assertEqual(prompt.temperature, 0.25)
        self.assertEqual(PluginSelector.objects.get(plugin=plugin_meta).search_terms, ["courses"])

    def test_apply_writes_the_plugin_once(self):
        """Test that applying a manifest to an existing plugin updates it once, not once per create() and save()."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        updates = []

        def handler(sender, plugin, **kwargs):
            updates.append(plugin)

        plugin_updated.connect(handler, weak=False)
        self.addCleanup(plugin_updated.disconnect, handler)
        # an unchanged manifest updates nothing, so the description is changed.
        manifest = json_object(copy.deepcopy(self.manifest_data))
        manifest["metadata"]["description"] = "An updated description."
        broker = self.SAMBrokerClass(request=self.request, manifest=parse_manifest(json.dumps(manifest)))
        response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertEqual(len(updates), 1)
        plugin = broker.plugin
        assert plugin is not None
        self.assertTrue(plugin.persisted)

    def test_plugin(self):
        """Test that the plugin property returns a SqlPlugin instance."""

        plugin = self.broker.plugin
        self.assertIsInstance(plugin, SqlPlugin)
        assert plugin is not None
        self.assertTrue(plugin.ready)

    def test_plugin_data(self):
        """Test that the plugin data matches the manifest spec."""
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)

        plugin_data = self.broker.plugin_data
        self.assertIsInstance(plugin_data, PluginDataSql)
        manifest = self.broker.manifest
        assert plugin_data is not None
        assert manifest is not None
        self.assertEqual(
            plugin_data.sql_query,
            manifest.spec.sqlData.sqlQuery,
            f"Plugin data sqlData.sql_query does not match manifest: {plugin_data.sql_query}\nmanifest_spec: {manifest.spec.sqlData.sqlQuery}",
        )
        # parameters: Optional[List[Parameter]] = Field(
        #     default=None,
        #     description="A JSON dict containing parameter names and data types. Example: {'unit': {'type': 'string', 'enum': ['Celsius', 'Fahrenheit'], 'description': 'The temperature unit to use.'}}",
        # )
        # Convert plugin_data.parameters to a list of Parameter Pydantic objects using the manifest's Parameter class
        manifest_params: List[Parameter] = manifest.spec.sqlData.parameters or []
        plugin_params_raw = plugin_data.parameters
        plugin_params: List[Parameter] = []
        if isinstance(plugin_params_raw, list) and plugin_params_raw and isinstance(plugin_params_raw[0], Parameter):
            plugin_params = plugin_params_raw
        elif isinstance(plugin_params_raw, list) and plugin_params_raw and isinstance(plugin_params_raw[0], dict):
            plugin_params = [Parameter(**p) for p in plugin_params_raw]
        elif isinstance(plugin_params_raw, dict) and "properties" in plugin_params_raw:
            # OpenAI/function-calling style dict
            properties = plugin_params_raw.get("properties", {})
            required = set(plugin_params_raw.get("required", []))
            for name, prop in properties.items():
                param_dict = dict(name=name)
                param_dict.update(prop)
                param_dict["required"] = name in required
                plugin_params.append(Parameter(**param_dict))

        # Build a lookup for plugin_params by name
        plugin_param_lookup = {p.name: p for p in plugin_params}

        for manifest_param in manifest_params:
            plugin_param = plugin_param_lookup.get(manifest_param.name)
            self.assertIsNotNone(
                plugin_param,
                f"Parameter '{manifest_param.name}' missing in plugin_data.parameters.\nplugin_params: {plugin_params}\nmanifest_params: {manifest_params}",
            )
            assert plugin_param is not None
            logger.debug(
                "Testing parameter '%s'\n - manifest: %s\n - plugin: %s",
                manifest_param.name,
                manifest_param,
                plugin_param,
            )
            self.assertEqual(
                manifest_param.name, plugin_param.name, f"Parameter 'name' mismatch for '{manifest_param.name}'"
            )
            self.assertEqual(
                manifest_param.type, plugin_param.type, f"Parameter 'type' mismatch for '{manifest_param.name}'"
            )
            self.assertEqual(
                manifest_param.description,
                plugin_param.description,
                f"Parameter 'description' mismatch for '{manifest_param.name}'",
            )
            self.assertEqual(
                manifest_param.required,
                plugin_param.required,
                f"Parameter 'required' mismatch for '{manifest_param.name}'",
            )
            self.assertEqual(
                manifest_param.enum, plugin_param.enum, f"Parameter 'enum' mismatch for '{manifest_param.name}'"
            )
            self.assertEqual(
                manifest_param.default,
                plugin_param.default,
                f"Parameter 'default' mismatch for '{manifest_param.name}'",
            )

        # testValues: Optional[List[TestValue]] = Field(
        #     default=None,
        #     description="A JSON dict containing test values for each parameter. Example: {'product_id': 1234}.",
        # )
        manifest_test_values: List[TestValue] = manifest.spec.sqlData.testValues or []
        plugin_test_values_raw = plugin_data.test_values or []
        plugin_test_values: List[TestValue] = []
        if (
            isinstance(plugin_test_values_raw, list)
            and plugin_test_values_raw
            and isinstance(plugin_test_values_raw[0], TestValue)
        ):
            plugin_test_values = plugin_test_values_raw
        elif (
            isinstance(plugin_test_values_raw, list)
            and plugin_test_values_raw
            and isinstance(plugin_test_values_raw[0], dict)
        ):
            plugin_test_values = [TestValue(**v) for v in plugin_test_values_raw]
        elif isinstance(plugin_test_values_raw, dict):
            # If plugin_test_values is a dict, treat each key as name and value as value
            plugin_test_values = [TestValue(name=k, value=v) for k, v in plugin_test_values_raw.items()]

        # Build a lookup for plugin_test_values by name
        plugin_test_value_lookup = {v.name: v for v in plugin_test_values}

        for manifest_test_value in manifest_test_values:
            plugin_test_value = plugin_test_value_lookup.get(manifest_test_value.name)
            self.assertIsNotNone(
                plugin_test_value,
                f"TestValue '{manifest_test_value.name}' missing in plugin_data.test_values.\nplugin_test_values: {plugin_test_values}\nmanifest_test_values: {manifest_test_values}",
            )
            assert plugin_test_value is not None
            self.assertEqual(
                manifest_test_value.name,
                plugin_test_value.name,
                f"TestValue 'name' mismatch for '{manifest_test_value.name}'",
            )
            self.assertEqual(
                manifest_test_value.value,
                plugin_test_value.value,
                f"TestValue 'value' mismatch for '{manifest_test_value.name}'",
            )

        # limit: Optional[int] = Field(
        #     default=100,
        #     gt=0,
        #     description="The maximum number of rows to return from the query. Must be a non-negative integer.",
        # )
        self.assertEqual(
            plugin_data.limit,
            manifest.spec.sqlData.limit,
            f"Plugin data sqlData.limit does not match manifest: {plugin_data.limit}\nmanifest_spec: {manifest.spec.sqlData.limit}",
        )

    def test_describe(self):
        """Test the describe() method returns a valid manifest response."""
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.debug("Describe response: %s", response.content.decode())

    def test_describe_needs_no_test_values(self):
        """A manifest that has no testValues can be described."""
        self.broker.apply(self.request, **self.kwargs)
        plugin_data = self.broker.plugin_data
        assert plugin_data is not None
        plugin_data.test_values = None
        sql_data = self.broker.plugin_data_orm2pydantic()
        assert sql_data is not None
        self.assertEqual(sql_data.testValues, [])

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
