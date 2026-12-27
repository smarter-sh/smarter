"""Test App Builder's management commands, and the manifests of App Builder's own resources."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.backoffice.llmtool.models import PluginDataWebsearch
from smarter.apps.backoffice.orchestrator import runtime
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.management.tests.base import CommandTestBase
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.utils import usable_secret
from smarter.apps.frontoffice.appbuilder.assistant.toolkit import ATTENDED_TOOLS
from smarter.apps.frontoffice.appbuilder.assistant.tools import TOOLS
from smarter.apps.frontoffice.appbuilder.const import APP_BUILDER_LLMCLIENT_NAME
from smarter.apps.frontoffice.appbuilder.management.commands import (
    export_app_builder_schema,
    initialize_app_builder,
)
from smarter.apps.frontoffice.appbuilder.projects import app_builder_llmclient
from smarter.apps.frontoffice.appbuilder.team import team_orchestrator
from smarter.apps.frontoffice.llmclient.models import LLMClientPlugin
from smarter.common.conf import smarter_settings

SEARCH_SECRET_NAME = "brave_search_api_key"
"""The Secret that App Builder's WebsearchPlugin names in its manifest."""


class TestAppBuilderCommands(CommandTestBase):
    """
    Test ``initialize_app_builder`` and ``export_app_builder_schema``.

    The first command is run for real, as the Smarter admin, with the manifests of App Builder's own resources. The
    tests prove that it can be run twice, that App Builder and every member of its team get the model that the operator
    chose, and that no member has a tool that needs the user's approval.

    App Builder must work with or without the Brave Search key, so two tests apply the manifests with and without the
    Secret. They apply the manifests again afterwards, so that the platform is left as it was. The schema is written to
    a temporary folder, and not over the committed file.
    """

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
        plugins = LLMClientPlugin.objects.filter(llmclient=llmclient)
        self.assertEqual([item.plugin_meta.name for item in plugins], ["app_builder_research"])
        team = team_orchestrator()
        assert team is not None
        runtime.check_may_run(team, self.non_admin_user)
        plan = runtime.plan_run(team)
        assert plan.coordinator is not None
        self.assertEqual(plan.coordinator.llmclient.name, "app_builder_planner")
        members = [harness.llmclient.name for harness in plan.participants]
        self.assertEqual(members, ["app_builder_writer", "app_builder_researcher", "app_builder_reviewer"])
        for harness in plan.all():
            self.assertEqual(harness.llmclient.default_model, smarter_settings.app_appbuilder_model)
            tools = set(harness.config["tools"])
            self.assertTrue(tools)
            # every tool exists, and none of them needs the person.
            self.assertLessEqual(tools, set(TOOLS) - ATTENDED_TOOLS)

    def test_without_a_search_key(self):
        """Without the Brave Search api key, App Builder is installed whole, and its plugin only reads web pages."""
        username = smarter_cached_objects.smarter_admin_user_profile.user.username
        # afterwards, apply the manifests again, as they are on this platform.
        self.addCleanup(call_command, "initialize_app_builder", username=username)
        with patch.object(initialize_app_builder, "usable_secret", return_value=None):
            call_command("initialize_app_builder", username=username)
        plugin = PluginDataWebsearch.objects.get(plugin__name="app_builder_research")
        self.assertFalse(plugin.search_enabled)
        self.assertTrue(plugin.fetch_enabled)
        self.assertIsNotNone(app_builder_llmclient())
        self.assertIsNotNone(team_orchestrator())

    def test_with_a_search_key(self):
        """Once the Secret exists, applying the manifests again adds the search."""
        admin = smarter_cached_objects.smarter_admin_user_profile
        username = admin.user.username
        self.addCleanup(call_command, "initialize_app_builder", username=username)
        if usable_secret(SEARCH_SECRET_NAME, admin.user) is None:
            secret = Secret(name=SEARCH_SECRET_NAME, user_profile=admin)
            secret.encrypted_value = Secret.encrypt("not-a-real-key")
            secret.save()
            # cleanups run last to first: the Secret is deleted, then the manifests are applied without it.
            self.addCleanup(secret.delete)
        call_command("initialize_app_builder", username=username)
        plugin = PluginDataWebsearch.objects.get(plugin__name="app_builder_research")
        self.assertTrue(plugin.search_enabled)
        self.assertTrue(plugin.fetch_enabled)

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
