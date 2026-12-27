"""Test Api v1 CLI commands for User."""

from http import HTTPStatus
from urllib.parse import urlencode

import yaml

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.account.models import User
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.api import SmarterApiVersions
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

from .base_class import ApiV1CliTestBase

KIND = SAMKinds.USER.value


logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.API_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


class TestApiCliV1User(ApiV1CliTestBase):
    """
    Test Api v1 CLI commands for User.

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, account, user_profile and token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    User.
    """

    def setUp(self):
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: KIND}
        self.query_params = urlencode({"name": self.non_admin_user.username, "username": self.non_admin_user.username})
        logger.debug("complete with kwargs %s, query_params: %s", self.kwargs, self.query_params)

    def validate_response(self, response: SmarterDictType) -> None:
        # validate the response and status are both good
        self.assertIsInstance(response, dict)

        # validate the structure of the response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.USER.value)

        # validate the metadata
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, data.keys())
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn(SAMMetadataKeys.NAME.value, metadata.keys())
        self.assertIn(SAMMetadataKeys.DESCRIPTION.value, metadata.keys())
        self.assertIn(SAMMetadataKeys.VERSION.value, metadata.keys())

    def validate_spec(self, data: SmarterDictType) -> None:
        self.assertIn(SAMKeys.SPEC.value, data.keys())
        spec = data[SAMKeys.SPEC.value]
        config = spec["config"]
        config_fields = ["firstName", "lastName", "email", "isStaff", "isActive"]
        for field in config_fields:
            assert field in config.keys(), f"{field} not found in config keys"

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
        path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK)
        self.validate_response(response)

        data = response[SmarterJournalApiResponseKeys.DATA]
        self.validate_spec(data)

    def test_apply(self) -> None:
        """Test apply command."""

        # retrieve the current manifest by calling "describe"
        logger.info("1.) get the manifest schema from the existing Account that we created in setup()")
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        logger.info("base response: %s, Status: %s", response, status)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        # muck up the manifest with some test data
        data = response[SmarterJournalApiResponseKeys.DATA]
        data[SAMKeys.SPEC.value] = {
            "config": {
                "firstName": "newName",
                "lastName": "newLastName",
                "email": "new@email.com",
                "isStaff": True,
                "isActive": True,
            }
        }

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
        config = data[SAMKeys.SPEC.value]["config"]
        self.assertEqual(config["firstName"], "newName")
        self.assertEqual(config["lastName"], "newLastName")
        self.assertEqual(config["email"], "new@email.com")
        self.assertEqual(config["isStaff"], True)
        self.assertEqual(config["isActive"], True)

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

        path = reverse(self.namespace + ApiV1CliReverseViews.get, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.USER.value)

        # validate the metadata
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, data.keys())
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn("count", metadata.keys())
        self.assertEqual(metadata["count"], 2, "Count is not 2: expected 1 admin and 1 mere mortal")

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

        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        logger.info("base response: %s, Status: %s", response, status)

        path = reverse(self.namespace + ApiV1CliReverseViews.deploy, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

        # verify that user is active
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.is_active)

    def test_undeploy(self) -> None:
        """Test undeploy command."""
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        logger.info("base response: %s, Status: %s", response, status)

        path = reverse(self.namespace + ApiV1CliReverseViews.undeploy, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)

    def command_url(self, view: str, name: str) -> str:
        """
        Return the url of a command for a user, with the one query parameter that the released CLI sends.

        :param view: The command's url name, e.g. ``ApiV1CliReverseViews.delete``.
        :param name: The username.
        :returns: The path and the query.
        """
        path = reverse(self.namespace + view, kwargs=self.kwargs)
        query = urlencode({"name": name})
        return f"{path}?{query}"

    def user_manifest(self, name: str, username: str, first_name: str) -> str:
        """Return a User manifest as YAML."""
        return yaml.dump(
            {
                "apiVersion": SmarterApiVersions.V1,
                "kind": KIND,
                "metadata": {"name": name, "username": username, "description": "A test user", "version": "1.0.0"},
                "spec": {
                    "config": {
                        "firstName": first_name,
                        "lastName": "User",
                        "email": f"{username}@example.com",
                        "isStaff": False,
                        "isActive": True,
                    }
                },
            }
        )

    def test_apply_again_and_delete(self) -> None:
        """A manifest whose name and username differ creates one user, updates them, and they are deleted by username."""
        username = f"test_cli_username_{self.hash_suffix}"
        self.addCleanup(User.objects.filter(username=username).delete)
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        for first_name in ("First", "Second"):
            with self.subTest(first_name=first_name):
                manifest = self.user_manifest(f"test_cli_name_{self.hash_suffix}", username, first_name)
                response, status = self.get_response(path=path, manifest=manifest)
                self.assertEqual(status, HTTPStatus.OK, response)
                self.assertEqual(User.objects.get(username=username).first_name, first_name)

        _, status = self.get_response(path=self.command_url(ApiV1CliReverseViews.delete, username))
        self.assertEqual(status, HTTPStatus.OK)
        self.assertFalse(User.objects.filter(username=username).exists())
        _, status = self.get_response(path=self.command_url(ApiV1CliReverseViews.delete, username))
        self.assertEqual(status, HTTPStatus.NOT_FOUND)

    def test_describe_a_user_of_another_account(self) -> None:
        """A superuser describes a user who doesn't belong to the superuser's account."""
        user, account, user_profile = mortal_user_factory()
        self.addCleanup(factory_account_teardown, user=user, account=account, user_profile=user_profile)
        response, status = self.get_response(path=self.command_url(ApiV1CliReverseViews.describe, user.username))
        self.assertEqual(status, HTTPStatus.OK)
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data["metadata"]["username"], user.username)

    def test_logs(self) -> None:
        """Test logs command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)
        response, status = self.get_response(path=path)
        logger.info("base response: %s, Status: %s", response, status)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.assertIsInstance(response, dict)
