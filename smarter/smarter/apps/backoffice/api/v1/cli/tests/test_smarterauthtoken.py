"""Test Api v1 CLI commands on API keys, by the kind AuthToken and by its deprecated name, SmarterAuthToken."""

from http import HTTPStatus
from typing import Tuple
from unittest.mock import patch
from urllib.parse import urlencode

from knox import crypto

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.drf.manifest.brokers.auth_token import SAMAuthToken
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.api import SmarterApiVersions
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.enum import SAMKeys, SAMMetadataKeys
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType

from .base_class import ApiV1CliTestBase

logger = logging.getSmarterLogger(
    __name__, any_switches=[waffle.SmarterWaffleSwitches.API_LOGGING, waffle.SmarterWaffleSwitches.PLUGIN_LOGGING]
)


class TestApiCliV1AuthToken(ApiV1CliTestBase):
    """
    Test Api v1 CLI commands for AuthToken.

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, account, user_profile and test_token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    Account.
    """

    kind = SAMKinds.AUTH_TOKEN_V2.value
    test_token_record: SmarterAuthToken
    test_token: str

    def setUp(self) -> None:
        """Set up test fixtures."""
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: self.kind}
        self.query_params = urlencode({"name": self.name})
        self.user = self.admin_user
        self.test_token_record, self.test_token = self.auth_token_factory()

    def tearDown(self) -> None:
        """Tear down test fixtures."""

        try:
            if self.test_token_record:
                self.test_token_record.delete()
        # pylint: disable=W0718
        except Exception as e:
            logger.error("Error deleting test_token record: %s", e)

        super().tearDown()

    def auth_token_factory(self) -> Tuple[SmarterAuthToken, str]:
        """Create a SmarterAuthToken record for testing."""

        auth_token_record, secret_token = SmarterAuthToken.objects.create(
            user_profile=self.user_profile,
            name=self.name,
            user=self.admin_user,
            description=f"{self.__class__.__name__} Test API Key",
            is_active=True,
        )  # type: ignore
        return auth_token_record, secret_token

    def validate_response(self, response: SmarterDictType) -> None:
        # validate the response and status are both good
        self.assertIsInstance(response, dict)

        # validate the structure of the response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], self.kind)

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
            "isActive",
            "username",
        ]
        for field in config_fields:
            assert field in config.keys(), f"{field} not found in config keys"

    def test_example_manifest(self) -> None:
        """Test example-manifest command."""

        kwargs = {"kind": self.kind}
        path = reverse(self.namespace + ApiV1CliReverseViews.example_manifest, kwargs=kwargs)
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

        # load the manifest from the yaml file
        manifest_data = read_manifest_file("smarter/apps/core/drf/tests/data/auth-token.yaml")
        manifest_data["kind"] = self.kind
        self.assertTrue(manifest_data, msg="the manifest is empty")

        # use the manifest to creata a new sqlconnection Pydantic model
        manifest = SAMAuthToken(**manifest_data)

        # dump the manifest to json
        manifest_json = json.loads(manifest.model_dump_json())

        # retrieve the current manifest by calling "describe"
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        response, status = self.get_response(path=path, data=manifest_json)

        self.assertEqual(status, HTTPStatus.OK)

        try:
            test_auth_token = SmarterAuthToken.objects.get(
                name="test_auth_token", user__username=manifest.spec.config.username
            )
            test_auth_token.delete()
        except SmarterAuthToken.DoesNotExist:
            self.fail("Test auth test_token was not created")

    def apply_new_key(self, name: str, username: str) -> tuple[str, SmarterAuthToken, str]:
        """
        Apply the manifest of a new API key, and delete the key after the test.

        :param name: The name of the key.
        :param username: The owner of the key.
        :returns: The response's message, the new key, and what was journaled.
        """
        manifest = read_manifest_file("smarter/apps/core/drf/tests/data/auth-token.yaml")
        manifest["kind"] = self.kind
        manifest["metadata"]["name"] = name
        manifest["spec"]["config"]["username"] = username
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        switch_is_active = waffle.switch_is_active

        def journal_is_on(switch_name: str) -> bool:
            """Turn the journal on, and leave every other switch as it is."""
            if switch_name == waffle.SmarterWaffleSwitches.ENABLE_JOURNAL:
                return True
            return switch_is_active(switch_name)

        with patch("smarter.apps.core.journal.http.queue_journal_entry") as queue_journal_entry:
            with patch("smarter.lib.django.waffle.switch_is_active", side_effect=journal_is_on):
                response, status = self.get_response(path=path, data=manifest)
        self.assertEqual(status, HTTPStatus.OK, response)
        queue_journal_entry.assert_called()
        journaled = str(queue_journal_entry.call_args_list)
        message = response[SmarterJournalApiResponseKeys.MESSAGE]
        return message, SmarterAuthToken.objects.get(name=name), journaled

    def test_apply_shows_the_token_of_a_new_key_once(self) -> None:
        """The owner who creates a key by manifest gets its token, which the journal doesn't contain."""
        name = f"test_new_key_{self.hash_suffix}".lower()
        message, auth_token, journaled = self.apply_new_key(name, self.admin_user.username)
        token = message.split()[-1]
        self.assertEqual(crypto.hash_token(token), auth_token.digest)
        self.assertNotIn(token, journaled)

        # the key exists now, so its token is gone.
        message, _, _ = self.apply_new_key(name, self.admin_user.username)
        self.assertNotIn("token", message)

    def test_apply_does_not_show_the_token_of_another_user(self) -> None:
        """An administrator who creates a key for another user doesn't get a token with which to act as that user."""
        name = f"test_other_key_{self.hash_suffix}".lower()
        message, auth_token, _ = self.apply_new_key(name, self.non_admin_user.username)
        self.assertEqual(auth_token.user, self.non_admin_user)
        self.assertEqual(auth_token.user_profile, self.non_admin_user_profile)
        self.assertNotIn("token", message)

        # the administrator changes the key, which still belongs to its owner.
        _, auth_token, _ = self.apply_new_key(name, self.non_admin_user.username)
        self.assertEqual(auth_token.user_profile, self.non_admin_user_profile)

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
        self.assertEqual(data[SAMKeys.KIND.value], self.kind)

        # validate the metadata
        self.assertIn(SmarterJournalApiResponseKeys.METADATA, data.keys())
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn("count", metadata.keys())
        self.assertEqual(metadata["count"], 2)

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
        kwargs = {"kind": self.kind}
        path = reverse(self.namespace + ApiV1CliReverseViews.deploy, kwargs=kwargs)
        query_params = urlencode({"name": self.test_token_record.name})
        url_with_query_params = f"{path}?{query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.test_token_record.refresh_from_db()
        self.assertTrue(self.test_token_record.is_active)
        self.assertEqual(response[SmarterJournalApiResponseKeys.DATA]["name"], self.test_token_record.name)

    def test_undeploy(self) -> None:
        """Test undeploy command."""
        kwargs = {"kind": self.kind}
        path = reverse(self.namespace + ApiV1CliReverseViews.undeploy, kwargs=kwargs)
        query_params = urlencode({"name": self.test_token_record.name})
        url_with_query_params = f"{path}?{query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.OK)
        self.test_token_record.refresh_from_db()
        self.assertFalse(self.test_token_record.is_active)
        self.assertEqual(response[SmarterJournalApiResponseKeys.DATA]["name"], self.test_token_record.name)

    def test_delete(self) -> None:
        """Test delete command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.delete, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        self.assertEqual(status, HTTPStatus.OK)
        self.assertIn("deleted successfully", response["message"])
        self.assertEqual(response["metadata"]["thing"], self.kind)
        self.assertEqual(response["api"], "smarter.sh/v1")
        self.assertIn("metadata", response)

        # verify the SmarterAuthToken was deleted
        try:
            SmarterAuthToken.objects.get(name=self.name, user=self.admin_user)
            self.fail("SqlConnection was not deleted")
        except SmarterAuthToken.DoesNotExist:
            pass

    def test_logs(self) -> None:
        """Test logs command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED)
        self.assertIsInstance(response, dict)


class TestApiCliV1SmarterAuthToken(TestApiCliV1AuthToken):
    """
    Test the same commands for the deprecated kind SmarterAuthToken.

    Its broker is a subclass of AuthToken's, so every command must work, and answer with the kind that was asked for.
    """

    kind = SAMKinds.AUTH_TOKEN.value

    def test_both_kinds_are_one_resource(self) -> None:
        """A key that is applied as a SmarterAuthToken is changed, not created again, as an AuthToken."""
        name = f"test_both_kinds_{self.hash_suffix}".lower()
        _, auth_token, _ = self.apply_new_key(name, self.admin_user.username)
        with patch.object(self, "kind", SAMKinds.AUTH_TOKEN_V2.value):
            _, applied_again, _ = self.apply_new_key(name, self.admin_user.username)
        self.assertEqual((applied_again.pk, applied_again.digest), (auth_token.pk, auth_token.digest))
