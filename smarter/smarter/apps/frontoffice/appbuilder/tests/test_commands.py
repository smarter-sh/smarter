"""Test App Builder's management commands, and the manifests of the resources that it is made of."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.management.tests.base import CommandTestBase
from smarter.apps.frontoffice.appbuilder.const import APP_BUILDER_LLMCLIENT_NAME
from smarter.apps.frontoffice.appbuilder.management.commands import (
    export_app_builder_schema,
    initialize_app_builder,
)
from smarter.apps.frontoffice.appbuilder.projects import app_builder_llmclient
from smarter.common.conf import smarter_settings


class TestAppBuilderCommands(CommandTestBase):
    """Test initialize_app_builder and export_app_builder_schema."""

    def test_initialize_app_builder(self):
        """The manifests apply, twice, as the Smarter admin's, with the LLM that the operator chose."""
        username = smarter_cached_objects.smarter_admin_user_profile.user.username
        for _ in range(2):
            call_command("initialize_app_builder", username=username)
        llmclient = app_builder_llmclient()
        assert llmclient is not None
        self.assertEqual(llmclient.name, APP_BUILDER_LLMCLIENT_NAME)
        self.assertEqual(llmclient.provider, smarter_settings.app_appbuilder_provider)
        self.assertEqual(llmclient.default_model, smarter_settings.app_appbuilder_model)
        self.assertFalse(llmclient.deployed)

    def test_a_user_of_another_account(self):
        with self.assertRaises(CommandError):
            call_command("initialize_app_builder", username="nobody-of-this-name")

    def test_a_manifest_that_fails(self):
        username = smarter_cached_objects.smarter_admin_user_profile.user.username
        with patch.object(initialize_app_builder.Command, "apply_manifests", return_value=["a.yaml: broken"]):
            with self.assertRaisesRegex(CommandError, "a.yaml: broken"):
                call_command("initialize_app_builder", username=username)

    def test_export_the_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schema.json"
            with patch.object(export_app_builder_schema, "SCHEMA_PATH", path):
                call_command("export_app_builder_schema")
            self.assertIn("AppProjectDetail", path.read_text(encoding="utf-8"))
