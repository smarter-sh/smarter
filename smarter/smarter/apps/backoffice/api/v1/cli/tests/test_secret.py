"""Test Api v1 CLI commands for secret."""

import os
from datetime import datetime, timezone
from http import HTTPStatus
from typing import Optional, Union
from urllib.parse import urlencode

from dateutil.relativedelta import relativedelta
from django.db.models.signals import post_delete

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.manifest.brokers.secret import SAMSecret
from smarter.apps.core.secret.models import Secret
from smarter.common.api import SmarterApiVersions
from smarter.common.utils import mask_string
from smarter.lib import json, logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType

from .base_class import ApiV1CliTestBase

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.API_LOGGING, SmarterWaffleSwitches.PLUGIN_LOGGING]
)


KIND = SAMKinds.SECRET.value
HERE = os.path.abspath(os.path.dirname(__file__))


class TestApiCliV1Secret(ApiV1CliTestBase):
    """
    Test Api v1 CLI commands for secret.

    This class is a subclass of ApiV1TestBase, which gives us access to the
    setUpClass and tearDownClass methods, which are used to uniformly
    create and delete a user, secret, user_profile and token record for
    testing purposes. ApiV1CliTestBase gives us access to the abstract methods
    that we need to implement in order to test the Api v1 CLI commands for
    Account.
    """

    def setUp(self):
        super().setUp()
        self.kwargs = {SAMKeys.KIND.value: KIND}

        self.kwargs = {SAMKeys.KIND.value: KIND}
        self.query_params = urlencode({"name": self.name})

        self.secret_description = "TestApiCliV1Secret test description of the secret"
        self.secret_value = "testSecretValue_" + self.hash_suffix
        self.secret_expiration = datetime.now(tz=timezone.utc) + relativedelta(months=6)

    def tearDown(self):
        try:
            secret = Secret.objects.get(name=self.name, user_profile=self.user_profile)
            secret.delete()
        except Secret.DoesNotExist:
            pass

        return super().tearDown()

    def secret_factory(self) -> Secret:
        """Create a secret object for testing purposes."""
        secret = Secret.objects.create(
            user_profile=self.user_profile,
            name=self.name,
            description=self.secret_description,
            encrypted_value=Secret.encrypt(value=self.secret_value),
            expires_at=self.secret_expiration,
        )
        return secret

    def validate_response(self, response: SmarterDictType) -> None:
        # validate the response and status are both good
        self.assertIsInstance(response, dict)

        # validate the structure of the response
        self.assertIn(SmarterJournalApiResponseKeys.DATA, response.keys())
        data = response[SmarterJournalApiResponseKeys.DATA]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.SECRET.value)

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
            "value",
            "expiration_date",
        ]
        for field in config_fields:
            assert field in config.keys(), f"{field} not found in config keys"

    def test_01_example_manifest(self) -> None:
        """Test example-manifest command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.manifest, kwargs=self.kwargs)
        response, status = self.get_response(path=path)
        logger.info("response=%s", response)
        self.assertEqual(status, HTTPStatus.OK)
        data = response[SCLIResponseGet.DATA.value]
        self.assertIsInstance(response, dict)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.SECRET.value)
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)

        self.validate_response(response)

        data = response[SmarterJournalApiResponseKeys.DATA]
        metadata = data[SAMKeys.METADATA.value]
        self.assertIn("description", metadata.keys())

        # spec
        self.validate_spec(data)

    def test_02_apply(self):
        """Test that we get OK response when passing a valid manifest to apply()."""
        # load the manifest from the yaml file
        manifest_data = read_manifest_file(os.path.join(HERE, "data", "good-secret.yaml"))
        self.assertTrue(manifest_data, msg="the manifest is empty")

        # use the manifest to creata a new sqlconnection Pydantic model
        manifest = SAMSecret(**manifest_data)

        # dump the manifest to json
        manifest_json = json.loads(manifest.model_dump_json())
        # model_dump_json() masks the value, and a new Secret needs the real one.
        manifest_json["spec"]["config"]["value"] = manifest.spec.config.value

        # retrieve the current manifest by calling "describe"
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        response, status = self.get_response(path=path, data=manifest_json)
        self.assertIsInstance(response, dict)
        logger.info("response=%s", json.dumps(response, indent=4))
        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")

        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")
        self.assertIsInstance(response, dict)
        self.assertEqual(response["message"], "Secret test_secret applied successfully")
        self.assertEqual(response["api"], SmarterApiVersions.V1)
        self.assertEqual(response["metadata"]["thing"], SAMKinds.SECRET.value)
        self.assertIsInstance(response["metadata"], dict)

        # apply returns the Secret's identity, and none of the broker's internals. describe
        # returns its manifest.
        self.assertEqual(
            response["data"],
            {"apiVersion": SmarterApiVersions.V1, "kind": SAMKinds.SECRET.value, "name": "test_secret"},
        )
        path = reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)
        response, status = self.get_response(path=f"{path}?{urlencode({'name': 'test_secret'})}")
        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")

        data: SmarterDictType = response["data"]
        self.assertIsInstance(data, dict)
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.SECRET.value)
        self.assertIsInstance(data.get(SAMKeys.METADATA.value, None), dict)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("name", None), manifest.metadata.name)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("description", None), manifest.metadata.description)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("version", None), manifest.metadata.version)

        manifest_metadata_tags = set(manifest.metadata.tags or [])
        response_metadata_tags = set(data.get(SAMKeys.METADATA.value, {}).get("tags", []) or [])
        self.assertEqual(
            response_metadata_tags,
            manifest_metadata_tags,
            msg=f"manifest={manifest_metadata_tags} response={response_metadata_tags}",
        )

        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_metadata_annotations = json.dumps(sort_annotations(manifest.metadata.annotations) or {})
        logger.debug("manifest_metadata_annotations=%s", manifest_metadata_annotations)

        response_metadata_annotations = json.dumps(
            sort_annotations(data.get(SAMKeys.METADATA.value, {}).get("annotations", {}) or {})
        )
        logger.debug("response_metadata_annotations=%s", response_metadata_annotations)

        self.assertEqual(
            manifest_metadata_annotations,
            response_metadata_annotations,
            msg=f"manifest={manifest_metadata_annotations} response={response_metadata_annotations}",
        )

        # the described manifest can be applied again: its masked value doesn't replace the credential.
        secret = Secret.objects.get(name="test_secret", user_profile=self.user_profile)
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        self.assertNotEqual(data["spec"]["config"]["value"], manifest.spec.config.value)
        data["metadata"]["description"] = "described, edited and applied again"
        path = reverse(self.namespace + ApiV1CliReverseViews.apply)
        response, status = self.get_response(path=path, data=data)
        self.assertEqual(status, HTTPStatus.OK, msg=f"response={response}")
        secret.refresh_from_db()
        self.assertEqual(secret.description, "described, edited and applied again")
        self.assertEqual(secret.get_secret(update_last_accessed=False), manifest.spec.config.value)

        # the masked text of another credential is refused.
        data["spec"]["config"]["value"] = "********1234"
        response, status = self.get_response(path=path, data=data)
        self.assertGreaterEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertIn("masked text", json.dumps(response))
        secret.refresh_from_db()
        self.assertEqual(secret.get_secret(update_last_accessed=False), manifest.spec.config.value)

    def test_03_describe(self):
        """Invoke the describe endpoint to verify that the Secret was created."""
        secret = self.secret_factory()
        self.assertIsInstance(secret, Secret)

        path = f"{reverse(self.namespace + ApiV1CliReverseViews.describe, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        logger.info("response=%s", response)

        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")
        self.assertIsInstance(response, dict)
        logger.debug("response=%s", json.dumps(response, indent=4))

        data: SmarterDictType = response[SCLIResponseGet.DATA.value]
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.SECRET.value)
        self.assertIsInstance(data.get(SAMKeys.METADATA.value, None), dict)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("name", None), self.name)

        # we should also be able to get the Secret by name
        path = f"{reverse(self.namespace + ApiV1CliReverseViews.get, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=path)
        logger.info("response=%s", response)
        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")
        self.assertIsInstance(response, dict)
        response = response["data"]
        self.assertIsInstance(response[SCLIResponseGet.DATA.value][SCLIResponseGetData.TITLES.value], list)
        self.assertIsInstance(response[SCLIResponseGet.DATA.value][SCLIResponseGetData.ITEMS.value], list)
        self.assertEqual(data[SAMKeys.KIND.value], SAMKinds.SECRET.value)
        self.assertEqual(data[SAMKeys.APIVERSION.value], SmarterApiVersions.V1)
        self.assertIsInstance(data.get(SAMKeys.METADATA.value, None), dict)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("name", None), self.name)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("description", None), self.secret_description)
        self.assertEqual(data.get(SAMKeys.METADATA.value, {}).get("version", None), "1.0.0")
        self.assertIn("tags", data.get(SAMKeys.METADATA.value, {}))
        self.assertIn("annotations", data.get(SAMKeys.METADATA.value, {}))

        spec: SmarterDictType = data.get(SAMKeys.SPEC.value, {})
        config: SmarterDictType = spec.get("config", {})
        self.assertIsInstance(config, dict)
        self.assertIn("value", config.keys())
        self.assertIn("expiration_date", config.keys())
        # the manifest serializer masks the secret value
        self.assertEqual(config["value"], mask_string(self.secret_value))

        raw_exp: Optional[Union[datetime, str]] = config.get("expiration_date")
        if not raw_exp:
            self.fail("expiration_date is None")
        if isinstance(raw_exp, str):
            if raw_exp.endswith("Z"):
                raw_exp = raw_exp[:-1] + "+00:00"
            actual_exp = datetime.fromisoformat(raw_exp)
        else:
            actual_exp = raw_exp
        expected_exp = self.secret_expiration
        actual_exp = actual_exp.replace(microsecond=(actual_exp.microsecond // 1000) * 1000)
        expected_exp = expected_exp.replace(microsecond=(expected_exp.microsecond // 1000) * 1000)
        self.assertEqual(actual_exp, expected_exp, msg=f"expected={expected_exp} actual={actual_exp}")

        secret.delete()

    def test_04_delete(self) -> None:
        """Test delete command."""
        called = {}

        def secret_post_delete(sender, instance, **kwargs):
            called["was_called"] = True

        post_delete.connect(secret_post_delete, sender=Secret)

        secret = self.secret_factory()
        self.assertIsInstance(secret, Secret)

        path = f"{reverse(self.namespace + ApiV1CliReverseViews.delete, kwargs=self.kwargs)}"
        url_with_query_params = f"{path}?{self.query_params}"
        response, status = self.get_response(path=url_with_query_params)

        logger.info("response=%s", response)

        self.assertEqual(status, HTTPStatus.OK, msg=f"path={path} response={response}")
        self.assertIsInstance(response, dict)
        self.assertEqual(response["message"], f"Secret {self.name} deleted successfully")

        post_delete.disconnect(secret_post_delete, sender=Secret)
        if not called.get("was_called"):
            self.fail("post_delete signal receiver was not called")

    def test_05_deploy(self) -> None:
        """Test deploy command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.deploy, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        logger.info("response=%s", response)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])

    def test_06_undeploy(self) -> None:
        """Test undeploy command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.undeploy, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)

        logger.info("response=%s", response)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])

    def test_07_logs(self) -> None:
        """Test logs command."""
        path = reverse(self.namespace + ApiV1CliReverseViews.logs, kwargs=self.kwargs)
        response, status = self.get_response(path=path)

        # validate the response and status are both good
        self.assertEqual(status, HTTPStatus.NOT_IMPLEMENTED.value)
        self.assertIsInstance(response, dict)

        logger.info("response=%s", response)

        error = response["error"]

        self.assertIn("description", error.keys())
        self.assertIn("errorClass", error.keys())
        self.assertIn("not implemented", error["description"])
