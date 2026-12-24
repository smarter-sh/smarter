# pylint: disable=wrong-import-position
"""Test SAMSkillPluginBroker."""

import os
from unittest import mock

from django.http import HttpRequest
from pydantic_core import ValidationError

from smarter.apps.backoffice.llmtool.manifest.brokers import SAMPluginBrokerError
from smarter.apps.backoffice.llmtool.manifest.brokers.skill_plugin import (
    SAMSkillPluginBroker,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.model import (
    SAMSkillPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.spec import (
    SAMSkillPluginSpec,
)
from smarter.apps.backoffice.llmtool.models import PluginDataSkill, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.skill import SkillPlugin
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotImplementedError,
)

from .base_classes.edge_cases import PluginBrokerEdgeCasesMixin

logger = logging.getSmarterLogger(__name__)


# pylint: disable=too-many-public-methods
class TestSmarterSkillPluginBroker(PluginBrokerEdgeCasesMixin, TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMSkillPluginBroker, using a manifest that contains its SKILL.md verbatim.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    plugin_class = SkillPlugin
    broker_module = "smarter.apps.backoffice.llmtool.manifest.brokers.skill_plugin"
    spec_kind = "skill"

    def setUp(self):
        super().setUp()
        self._broker_class = SAMSkillPluginBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("skill-plugin.yaml")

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
    def SAMBrokerClass(self) -> type[SAMSkillPluginBroker]:
        return SAMSkillPluginBroker

    @property
    def broker(self) -> SAMSkillPluginBroker:
        return super().broker  # type: ignore

    def test_setup(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSkillPluginBroker)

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
            manifest.spec.skillData.skill = "---\nname: x\ndescription: y\n---\n"  # type: ignore[misc]

    def test_sam_broker_initialization(self):
        """Test that the SAMSkillPlugin model can be initialized from the manifest data."""
        manifest_metadata = self.manifest_data["metadata"]
        manifest_spec = self.manifest_data["spec"]
        assert manifest_metadata is not None
        assert manifest_spec is not None
        SAMSkillPlugin(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMPluginCommonMetadata(**manifest_metadata),
            spec=SAMSkillPluginSpec(**manifest_spec),
        )

    def test_broker_initialization(self):
        """Test the broker kind and ORM model class."""
        broker: SAMSkillPluginBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSkillPluginBroker)
        self.assertEqual(broker.kind, "SkillPlugin")
        self.assertIs(broker.ORMModelClass, PluginDataSkill)
        self.assertIs(broker.SAMModelClass, SAMSkillPlugin)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that the broker can serialize itself to JSON."""
        self.assertIsInstance(json.loads(json.dumps(self.broker.to_json())), dict)

    def test_manifest_initialization(self):
        """Test that the broker can be initialized from a manifest."""
        self.assertIsInstance(self.SAMBrokerClass(self.request, self.broker.manifest), SAMSkillPluginBroker)

    def test_manifest_model_initialization(self):
        """Test that a SAMSkillPlugin can be initialized from a dump of the manifest model."""
        manifest = self.broker.manifest
        assert manifest is not None
        self.assertIsInstance(SAMSkillPlugin(**manifest.model_dump()), SAMSkillPlugin)

    def test_formatted_class_name(self):
        """Test the formatted class name."""
        self.assertIn("SAMSkillPluginBroker", self.broker.formatted_class_name)

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMSkillPlugin, whose SKILL.md is verbatim."""
        manifest = self.broker.manifest
        self.assertIsInstance(manifest, SAMSkillPlugin)
        manifest_spec = self.manifest_data["spec"]
        assert manifest is not None
        assert manifest_spec is not None
        self.assertEqual(manifest.spec.skillData.skill, manifest_spec["skillData"]["skill"])

    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_example_manifest(response))
        data = json.loads(response.content)["data"]
        self.assertIsInstance(SAMSkillPlugin(**data), SAMSkillPlugin)

    def test_get(self):
        """Test the get() method returns a valid manifest response."""
        response = self.broker.get(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_get(response))

    def test_apply(self):
        """Test that apply() stores the verbatim SKILL.md and its bundled files."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_apply(response))
        manifest = self.broker.manifest
        plugin = self.broker.plugin
        assert manifest is not None
        assert plugin is not None
        plugin_data = plugin.plugin_data
        self.assertIsInstance(plugin_data, PluginDataSkill)
        plugin_selector = plugin.plugin_selector
        plugin_prompt = plugin.plugin_prompt
        assert plugin_data is not None
        assert plugin_selector is not None
        assert plugin_prompt is not None
        self.assertEqual(plugin_data.skill_document, manifest.spec.skillData.skill)
        self.assertEqual(set(plugin_data.resources), set(manifest.spec.skillData.resources or {}))
        self.assertEqual(manifest.spec.selector.directive, plugin_selector.directive)
        self.assertEqual(manifest.spec.prompt.model, plugin_prompt.model)

    def test_apply_invalidates_cached_remote_skill(self):
        """Test that apply() invalidates a remote skill's cached copy, before the plugin retrieves it."""
        url = "https://github.com/anthropics/skills/tree/main/skills/pdf"
        manifest = mock.MagicMock()
        manifest.spec.skillData.source.url = url
        with (
            mock.patch.object(SAMSkillPluginBroker, "manifest", new_callable=mock.PropertyMock, return_value=manifest),
            mock.patch.object(SAMSkillPluginBroker, "plugin", new_callable=mock.PropertyMock, return_value=None),
            mock.patch(f"{self.broker_module}.retrieve_skill") as retrieve_skill,
        ):
            with self.assertRaises(SAMPluginBrokerError):
                self.broker.apply(self.request, **self.kwargs)
        retrieve_skill.invalidate.assert_called_once_with(url)

    def test_apply_verbatim_skill_invalidates_nothing(self):
        """Test that apply() of a skill written in the manifest does not touch the cache."""
        with mock.patch(f"{self.broker_module}.retrieve_skill") as retrieve_skill:
            response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        retrieve_skill.invalidate.assert_not_called()

    def test_apply_then_describe(self):
        """Test that describe() renders an applied plugin as the manifest author wrote it."""
        self.broker.apply(self.request, **self.kwargs)
        manifest = self.broker.manifest
        manifest_spec = self.manifest_data["spec"]
        assert manifest is not None
        assert manifest_spec is not None
        broker = self.SAMBrokerClass(self.request, name=manifest.metadata.name)
        spec = broker.plugin_skill_spec_orm2pydantic()
        self.assertIsInstance(spec, SAMSkillPluginSpec)
        assert spec is not None
        self.assertEqual(spec.skillData.skill, manifest_spec["skillData"]["skill"])

        response = self.broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        self.assertEqual(data["spec"]["skillData"]["skill"], manifest_spec["skillData"]["skill"])

    def test_plugin(self):
        """Test that the plugin property returns a ready SkillPlugin."""
        plugin = self.broker.plugin
        self.assertIsInstance(plugin, SkillPlugin)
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
