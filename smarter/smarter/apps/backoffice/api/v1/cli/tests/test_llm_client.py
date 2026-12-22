"""Test Api v1 CLI commands for LLMClient."""

from http import HTTPStatus
from typing import Optional
from urllib.parse import urlencode

import yaml

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.api import SmarterApiVersions
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

from .base_class import ApiV1CliTestBase

KIND = SAMKinds.LLM_CLIENT.value


class TestApiCliV1LLMClient(ApiV1CliTestBase):
    """
    Test Api v1 CLI commands for LLMClient.

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, account, user_profile and token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    Account.
    """

    llmclient: Optional[LLMClient] = None

    def setUp(self):
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: KIND}
        self.query_params = urlencode({"name": self.name})

    def tearDown(self):
        if self.llmclient:
            self.llmclient.delete()
        super().tearDown()

    def llmclient_factory(self):
        LLMClient.objects.filter(user_profile=self.user_profile, name=self.name).delete()
        llmclient = LLMClient.objects.create(
            name=self.name,
            user_profile=self.user_profile,
            description="Test LLMClient",
            version="1.0.0",
            subdomain=None,
            custom_domain=None,
            deployed=False,
            app_name="Smarter",
            app_assistant="Smarty Pants",
            app_welcome_message="Welcome to Smarter!",
        )
        return llmclient

    def validate_response(self, response: SmarterDictType) -> None:
        # validate the response and status are both good
        self.assertIsInstance(response, dict)

        # validate the structure of the response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.LLM_CLIENT.value)

        # validate the metadata
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, data.keys())
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn(SAMMetadataKeys.NAME.value, metadata.keys())
        self.assertIn(SAMMetadataKeys.DESCRIPTION.value, metadata.keys())
        self.assertIn(SAMMetadataKeys.VERSION.value, metadata.keys())

    def validate_spec(self, data: SmarterDictType) -> None:
        self.assertIn(SAMKeys.SPEC.value, data.keys())
        spec = data[SAMKeys.SPEC.value]
        self.assertIn("styles", spec["config"])
        config = spec["config"]["prompt"]
        config_fields = [
            "subdomain",
            "customDomain",
            "deployed",
            "defaultModel",
            "defaultSystemRole",
            "defaultTemperature",
            "defaultMaxTokens",
            "appName",
            "appAssistant",
            "appWelcomeMessage",
            "appExamplePrompts",
            "appPlaceholder",
            "appInfoUrl",
            "appFileAttachment",
        ]
        for field in config_fields:
            assert field in config.keys(), f"{field} not found in config keys: {config.keys()}"

        # dnsVerificationStatus is read-only, so it is in the status, not in spec.config.
        status = data.get(SAMKeys.STATUS.value)
        if status:
            self.assertIn("dnsVerificationStatus", status.keys())

    def test_example_manifest(self) -> None:
        """Test example-manifest command."""

        path = reverse(self.namespace + ApiV1CliReverseViews.example_manifest, kwargs=self.kwargs)
        response, status = self.get_response(path=path)
        self.assertEqual(status, HTTPStatus.OK)
        self.validate_response(response)
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.validate_spec(data)

    def test_describe(self) -> None:
        """Test describe command."""
        self.llmclient = self.llmclient_factory()

        path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK)
        self.validate_response(response)

        data = response[SmarterJournalApiResponseKeys.DATA]
        self.validate_spec(data)

        # verify the data matches the llmclient
        self.assertEqual(data[SAMKeys.METADATA.value][SAMMetadataKeys.NAME.value], self.llmclient.name)
        self.assertEqual(data[SAMKeys.METADATA.value][SAMMetadataKeys.DESCRIPTION.value], self.llmclient.description)
        self.assertEqual(data[SAMKeys.METADATA.value][SAMMetadataKeys.VERSION.value], self.llmclient.version)

        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["deployed"], self.llmclient.deployed)
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appName"], self.llmclient.app_name)
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appAssistant"], self.llmclient.app_assistant)
        self.assertEqual(
            data[SAMKeys.SPEC.value]["config"]["prompt"]["appWelcomeMessage"], self.llmclient.app_welcome_message
        )

    def test_apply(self) -> None:
        """Test apply command."""

        self.llmclient = self.llmclient_factory()

        # retrieve the current manifest by calling 'describe'
        path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        # muck up the manifest with some test data
        data = response[SmarterJournalApiResponseKeys.DATA]
        data[SAMKeys.SPEC.value] = {
            "config": {
                "prompt": {
                    "deployed": True,
                    "defaultModel": "gpt-2",
                    "defaultSystemRole": "You are a helpful assistant.",
                    "defaultTemperature": 1.0,
                    "defaultMaxTokens": 100,
                    "appName": "newName",
                    "appAssistant": "newAssistant",
                    "appWelcomeMessage": "newWelcomeMessage",
                    "appExamplePrompts": ["newExamplePrompts"],
                    "appPlaceholder": "newPlaceholder",
                    "appInfoUrl": "http://new.com",
                    "appFileAttachment": False,
                },
                "styles": {
                    "appBackgroundImageUrl": "https://cdn.smarter.sh/cms/img/graydots.png",
                    "appLogoUrl": "https://cdn.smarter.sh/images/logo/smarter-crop.png",
                },
            }
        }
        data[SAMKeys.METADATA.value]["description"] = "new description"

        # pop the status bc its read-only
        data.pop(SAMKeys.STATUS.value)

        # convert the data back to yaml, since this is what the cli usually sends
        manifest = yaml.dump(data)
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        response, status = self.get_response(path=path, manifest=manifest)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        # requery and validate our changes
        path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        # validate our changes
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.METADATA.value]["description"], "new description")
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["deployed"], True)
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appName"], "newName")
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appAssistant"], "newAssistant")
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appWelcomeMessage"], "newWelcomeMessage")
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appExamplePrompts"], ["newExamplePrompts"])
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appPlaceholder"], "newPlaceholder")
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appInfoUrl"], "http://new.com")
        self.assertEqual(
            data[SAMKeys.SPEC.value]["config"]["styles"]["appBackgroundImageUrl"],
            "https://cdn.smarter.sh/cms/img/graydots.png",
        )
        self.assertEqual(
            data[SAMKeys.SPEC.value]["config"]["styles"]["appLogoUrl"],
            "https://cdn.smarter.sh/images/logo/smarter-crop.png",
        )
        self.assertEqual(data[SAMKeys.SPEC.value]["config"]["prompt"]["appFileAttachment"], False)

    @staticmethod
    def _validate_titles(data: dict) -> bool:
        """
        Return whether the get response's data has a list of titles, each a dict with a name and a type.

        :param data: The ``data`` dict of the get response, which holds ``titles`` and ``items``.
        :returns: True if the titles are valid.
        """
        if "titles" not in data:
            return False

        for item in data["titles"]:
            if not isinstance(item, dict):
                return False
            if "name" not in item or "type" not in item:
                return False

        return True

    @staticmethod
    def _validate_items(data: dict) -> bool:
        """
        Return whether each item of the get response's data is a dict whose keys are the titles' names.

        :param data: The ``data`` dict of the get response, which holds ``titles`` and ``items``.
        :returns: True if the items are valid.
        """
        if "items" not in data or "titles" not in data:
            return False

        title_names = {title["name"] for title in data["titles"]}

        for item in data["items"]:
            if not isinstance(item, dict):
                return False
            if set(item.keys()) != title_names:
                return False

        return True

    def test_get(self) -> None:
        """Test get command."""

        # create an llmclient so that we have something to get.
        self.llmclient = self.llmclient_factory()

        path = reverse(self.namespace + ApiV1CliReverseViews.get, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.LLM_CLIENT.value)

        # validate the metadata
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, data.keys())
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn("count", metadata.keys())
        self.assertEqual(metadata["count"], 1)

        # validate the response data dict, that it has both titles and items
        self.assertIn("data", data.keys())
        data = data["data"]
        self.assertIn("titles", data.keys())
        self.assertIn("items", data.keys())

        if not self._validate_titles(data):
            self.fail(f"Titles are not valid: {data}")

        if not self._validate_items(data):
            self.fail(f"Items are not valid: {data}")

    def test_deploy(self) -> None:
        """Test deploy command."""
        # create an llmclient so that we have something to deploy
        self.llmclient = self.llmclient_factory()

        path = reverse(self.namespace + ApiV1CliReverseViews.deploy, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        _, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.llmclient.refresh_from_db()
        self.assertTrue(self.llmclient.deployed)

    def test_undeploy(self) -> None:
        """Test undeploy command."""

        # create an llmclient so that we have something to undeploy
        self.llmclient = self.llmclient_factory()

        path = reverse(self.namespace + ApiV1CliReverseViews.undeploy, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        _, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.llmclient.refresh_from_db()
        self.assertFalse(self.llmclient.deployed)

    def test_logs(self) -> None:
        """Test that logs answers 501, because LLMClient logs are not implemented (#1163)."""
        path = reverse(self.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)
        error = response["error"]
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])

    def test_delete(self) -> None:
        """Test delete command."""
        # create an llmclient so that we have something to delete
        self.llmclient = self.llmclient_factory()

        path = reverse(self.namespace + ApiV1CliReverseViews.delete, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        _, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)

        # verify the llmclient was deleted
        try:
            LLMClient.objects.get(name=self.name, user_profile=self.user_profile)
            self.fail("LLMClient was not deleted")
        except LLMClient.DoesNotExist:
            pass
