# pylint: disable=wrong-import-position
"""Test api/v1/cli endpoints on a static plugin, by the kind StaticPlugin and by its deprecated name, Plugin."""

import os
from http import HTTPStatus
from urllib.parse import urlencode

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.api import SmarterApiVersions
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.enum import SAMKeys, SCLIResponseGet, SCLIResponseGetData

from .base_class import ApiV1CliTestBase

HERE = os.path.abspath(os.path.dirname(__file__))

logger = logging.getSmarterLogger(__name__)


class TestApiV1CliStaticPlugin(ApiV1CliTestBase):
    """Test api/v1/cli endpoints on the kind StaticPlugin."""

    kind = SAMKinds.STATIC_PLUGIN_V2.value

    def setUp(self):
        super().setUp()
        self.path = os.path.join(HERE, "data")
        self.good_manifest_path = os.path.join(self.path, "good-plugin-manifest.yaml")
        # the kind of the file's manifest is the deprecated one.
        manifest = self.get_readonly_yaml_file(self.good_manifest_path)
        assert isinstance(manifest, dict)
        self.good_manifest = {**manifest, SAMKeys.KIND.value: self.kind}
        self.kwargs = {SAMKeys.KIND.value: self.kind}
        self.query_params = urlencode({"name": "cli_test_plugin"})

    def test_deploy(self):

        path = f"{reverse(self.namespace + ApiV1CliReverseViews.deploy, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED)
        self.assertIn("not implemented", response["error"]["description"])

    def test_logs(self):
        path = f"{reverse(self.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED)
        self.assertIn("not implemented", response["error"]["description"])

    def test_example_manifest(self):
        path = reverse(self.namespace + ApiV1CliReverseViews.manifest, kwargs=self.kwargs)
        response, status = self.get_response(path=path)
        data = response[SCLIResponseGet.DATA.value]
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)
        self.assertEqual(data[SAMKeys.KIND.value], self.kind)
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)

    def test_valid_manifest(self):
        """Test that we get OK response when passing a valid manifest."""

        # create a Plugin from a valid manifest
        path = reverse(self.namespace + ApiV1CliReverseViews.apply, kwargs=None)
        response, status = self.get_response(path, manifest=self.good_manifest)  # type: ignore[arg-type]

        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)
        self.assertIn("applied successfully", response["message"])

        # invoke the describe endpoint to verify that the Plugin was created
        path = f"{reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        logger.info("describe() - raw response: %s", response)

        data = response["data"]

        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], self.kind)
        self.assertIsInstance(data.get(SAMKeys.METADATA.value, None), dict)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("name", None), "cli_test_plugin")

        # we should also be able to get the Plugin by name
        path = f"{reverse(self.namespace + ApiV1CliReverseViews.get, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=path)
        logger.debug("get() raw response: %s", response)

        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)
        data = response["data"]
        self.assertIsInstance(data[SCLIResponseGet.DATA.value], dict)

        self.assertIsInstance(data[SCLIResponseGet.DATA.value][SCLIResponseGetData.TITLES.value], list)
        self.assertIsInstance(data[SCLIResponseGet.DATA.value][SCLIResponseGetData.ITEMS.value], list)
        self.assertEqual(data[SAMKeys.KIND.value], self.kind)
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)

        path = f"{reverse(self.namespace + ApiV1CliReverseViews.delete, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)
        self.assertEqual(response["message"], f"{self.kind} cli_test_plugin deleted successfully")
        with self.assertRaises(PluginMeta.DoesNotExist):
            PluginMeta.objects.get(name=self.name, user_profile__account=self.account)


class TestApiV1CliPlugin(TestApiV1CliStaticPlugin):
    """
    Test the same endpoints on the deprecated kind Plugin.

    Its broker is a subclass of StaticPlugin's, so every command must work, and answer with the kind that was asked for.
    """

    kind = SAMKinds.STATIC_PLUGIN.value

    def call(self, command: str, kind: str) -> tuple[dict, int]:
        """
        Send a command for the test plugin.

        :param command: The command's url name.
        :param kind: The kind by which to name the plugin.
        :returns: The response and its status.
        """
        path = reverse(self.namespace + command, kwargs={SAMKeys.KIND.value: kind})
        return self.get_response(path=f"{path}?{self.query_params}")

    def test_both_kinds_are_one_resource(self):
        """A plugin that is applied as a Plugin is described, applied again and deleted as a StaticPlugin."""
        current_kind = SAMKinds.STATIC_PLUGIN_V2.value
        path = reverse(self.namespace + ApiV1CliReverseViews.apply, kwargs=None)
        response, status = self.get_response(path, manifest=self.good_manifest)  # type: ignore[arg-type]
        self.assertEqual(status, HTTPStatus.OK, response)
        plugins = PluginMeta.objects.filter(name="cli_test_plugin", user_profile=self.user_profile)
        self.addCleanup(plugins.delete)
        plugin = plugins.get()

        response, status = self.call(ApiV1CliReverseViews.describe, current_kind)
        self.assertEqual(status, HTTPStatus.OK, response)
        self.assertEqual(response["data"][SAMKeys.KIND.value], current_kind)

        manifest = {**self.good_manifest, SAMKeys.KIND.value: current_kind}
        response, status = self.get_response(path, manifest=manifest)  # type: ignore[arg-type]
        self.assertEqual(status, HTTPStatus.OK, response)
        self.assertEqual(plugins.get().pk, plugin.pk)

        response, status = self.call(ApiV1CliReverseViews.delete, current_kind)
        self.assertEqual(status, HTTPStatus.OK, response)
        self.assertFalse(plugins.exists())
