"""Test Api v1 CLI commands for account."""

from http import HTTPStatus
from urllib.parse import urlencode

import yaml

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.api import SmarterApiVersions
from smarter.lib import json, logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

from .base_class import ApiV1CliTestBase

KIND = SAMKinds.ACCOUNT.value


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.API_LOGGING])


class TestApiCliV1Account(ApiV1CliTestBase):
    """
    Test Api v1 CLI commands for account.

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, account, user_profile and token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    Account.
    """

    def setUp(self):
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: KIND}
        self.name = self.account.name
        self.query_params = urlencode({"name": self.name})
        logger.debug(
            "Setup test with kwargs: %s and query_params: %s",
            json.dumps(self.kwargs),
            json.dumps(self.query_params),
        )

    def validate_response(self, response: SmarterDictType) -> None:
        # validate the response and status are both good
        self.assertIsInstance(response, dict)

        # validate the structure of the response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.ACCOUNT.value)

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
        config_fields = [
            "companyName",
            "phoneNumber",
            "address1",
            "address2",
            "city",
            "state",
            "postalCode",
            "country",
            "language",
            "timezone",
            "currency",
        ]
        for field in config_fields:
            assert field in config.keys(), f"{field} not found in config keys"

    def test_example_manifest(self) -> None:
        """Test example-manifest command."""

        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.example_manifest, kwargs=self.kwargs)
        response, status = self.get_response(path=path)
        self.assertEqual(status, HTTPStatus.OK.value)
        self.validate_response(response)

        data = response[SmarterJournalApiResponseKeys.DATA]
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn("accountNumber", metadata.keys())

        # spec
        self.validate_spec(data)

    def test_describe(self) -> None:
        """Test describe command."""
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        self.assertEqual(status, HTTPStatus.OK.value)
        self.validate_response(response)

        data = response[SmarterJournalApiResponseKeys.DATA]
        self.validate_spec(data)

    def test_apply(self) -> None:
        """
        Test apply command as follows:

        - call describe() and store the result
        - edit the result and call apply() and verify the results against our control set
        - call describe to verify that the changes were persisted.
        """

        logger.info("1.) get the manifest schema from the existing Account that we created in setup()")
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        logger.info("base response: %s, Status: %s", response, status)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK.value)
        self.assertIsInstance(response, dict)

        # modify the existing address information for the account
        data = response[SmarterJournalApiResponseKeys.DATA]
        change_set = data[SAMKeys.SPEC.value]["config"]
        change_set["address1"] = "Avenida Reforma 222"
        change_set["address2"] = "Piso 19"
        change_set["city"] = "CDMX"
        change_set["companyName"] = "test data"
        change_set["country"] = "MX"
        change_set["currency"] = "MXN"
        change_set["language"] = "es-ES"
        change_set["phoneNumber"] = "+1 617 834 6172"
        change_set["postalCode"] = "06600"
        change_set["state"] = "CDMX"
        change_set["timezone"] = "America/Mexico_City"
        data[SAMKeys.SPEC.value]["config"] = change_set

        # pop the status bc its read-only, if it exists
        # our expected outcome is that it does exist.
        if data.get(SAMKeys.STATUS.value):
            data.pop(SAMKeys.STATUS.value)
        else:
            logger.warning("Expected status to be present in the manifest data, but it was not found.")

        # convert the data back to yaml, since this is what the cli usually receives
        manifest = yaml.dump(data)
        logger.debug("Modified manifest to apply: %s", manifest)
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.apply)

        logger.info("2.) apply the modified manifest to update the existing Account")
        response, status = self.get_response(path=path, manifest=manifest)
        logger.info("Modified response: %s, Status: %s", response, status)

        self.assertEqual(status, HTTPStatus.OK.value)
        self.assertIsInstance(response, dict)

        # top level apply response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        self.assertIn(SmarterJournalApiResponseKeys.MESSAGE, response.keys())
        self.assertIn(SmarterJournalApiResponseKeys.API, response.keys())
        self.assertIn(SmarterJournalApiResponseKeys.THING, response[SmarterJournalApiResponseKeys.METADATA])
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, response.keys())

        # apply returns the Account's identity, and none of the broker's internals. describe,
        # below, returns its data.
        self.assertEqual(
            response[SmarterJournalApiResponseKeys.DATA],
            {"apiVersion": "smarter.sh/v1", "kind": "Account", "name": data[SAMKeys.METADATA.value]["name"]},
        )

        logger.info("3.) re-query and validate that our changes are present when we call describe.")
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)
        logger.info("Re-queried response: %s, Status: %s", response, status)

        self.assertEqual(status, HTTPStatus.OK.value)
        self.assertIsInstance(response, dict)

        # validate our changes
        data = response[SmarterJournalApiResponseKeys.DATA]
        config = data[SAMKeys.SPEC.value]["config"]
        self.assertEqual(
            config["companyName"], "test data", f"companyName did not persist correctly in apply: {config}"
        )
        self.assertEqual(
            config["phoneNumber"], "+1 617 834 6172", f"phoneNumber did not persist correctly in apply: {config}"
        )
        self.assertEqual(
            config["address1"], "Avenida Reforma 222", f"address1 did not persist correctly in apply: {config}"
        )
        self.assertEqual(config["address2"], "Piso 19", f"address2 did not persist correctly in apply: {config}")
        self.assertEqual(config["city"], "CDMX", f"city did not persist correctly in apply: {config}")
        self.assertEqual(config["state"], "CDMX", f"state did not persist correctly in apply: {config}")
        self.assertEqual(config["postalCode"], "06600", f"postalCode did not persist correctly in apply: {config}")
        self.assertEqual(config["country"], "MX", f"country did not persist correctly in apply: {config}")
        self.assertEqual(config["language"], "es-ES", f"language did not persist correctly in apply: {config}")
        self.assertEqual(
            config["timezone"], "America/Mexico_City", f"timezone did not persist correctly in apply: {config}"
        )
        self.assertEqual(config["currency"], "MXN", f"currency did not persist correctly in apply: {config}")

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
                logger.error("Item is not a dict: %s %s", item, type(item))
                return False
            if set(item.keys()) != title_names:
                logger.error("Item keys do not match title names: %s vs %s", item.keys(), title_names)
                return False

        return True

    def test_get(self) -> None:
        """Test get command."""

        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.get, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK.value)
        self.assertIsInstance(response, dict)

        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.ACCOUNT.value)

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
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.deploy, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])

    def test_undeploy(self) -> None:
        """Test undeploy command."""
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.undeploy, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])

    def test_logs(self) -> None:
        """Test logs command."""
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK.value)
        self.assertIsInstance(response, dict)

    def test_delete(self) -> None:
        """Test delete command."""
        path = reverse(ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.delete, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED)
        self.assertIsInstance(response, dict)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])
