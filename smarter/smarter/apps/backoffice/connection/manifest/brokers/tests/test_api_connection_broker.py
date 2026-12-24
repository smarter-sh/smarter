# pylint: disable=wrong-import-position
"""Test SAMApiConnectionBroker."""

import os
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from pydantic_core import ValidationError

from smarter.apps.backoffice.connection.manifest.brokers import SAMConnectionBrokerError
from smarter.apps.backoffice.connection.manifest.brokers.api_connection import (
    SAMApiConnectionBroker,
)
from smarter.apps.backoffice.connection.manifest.brokers.connection_base import (
    SAMConnectionBaseBroker,
)
from smarter.apps.backoffice.connection.manifest.models.api_connection.model import (
    SAMApiConnection,
)
from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotImplementedError,
    SAMBrokerPermissionError,
)
from smarter.lib.typing import required

from .base_classes.connection_base import TestSmarterConnectionBrokerBase

logger = logging.getSmarterLogger(__name__)


class TestSmarterApiConnectionBroker(TestSmarterConnectionBrokerBase):
    """Test the Smarter SAMApiConnectionBroker."""

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._broker_class = SAMApiConnectionBroker
        self._manifest_filespec = self.get_data_full_filepath("api-connection-broker.yaml")

    @property
    def SAMBrokerClass(self) -> type[SAMApiConnectionBroker]:
        return SAMApiConnectionBroker

    @property
    def broker(self) -> SAMApiConnectionBroker:
        return super().broker  # type: ignore

    def apply_manifest(self):
        """Apply the test manifest and verify the response."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_apply(response))
        return response

    def test_setup(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self.assertIsInstance(self.broker, SAMApiConnectionBroker)

    def test_broker_properties(self):
        """Test the broker's class and descriptive properties."""
        self.assertEqual(self.broker.kind, "ApiConnection")
        self.assertIs(self.broker.ORMModelClass, ApiConnection)
        self.assertIs(self.broker.ORMMetaModelClass, ApiConnection)
        self.assertIs(self.broker.SAMModelClass, SAMApiConnection)
        self.assertEqual(self.broker.SerializerClass.__name__, "ApiConnectionSerializer")
        self.assertIn("SAMApiConnectionBroker", self.broker.formatted_class_name)

    def test_manifest(self):
        """Test that the manifest property returns an immutable SAMApiConnection."""
        manifest = self.broker.manifest
        self.assertIsInstance(manifest, SAMApiConnection)
        assert manifest is not None
        self.assertEqual(manifest.metadata.name, "test_api_connection")
        with self.assertRaises(ValidationError):
            # deliberately assigns to a frozen field, to test that the manifest is immutable.
            manifest.metadata.name = "NewManifestName"  # type: ignore[misc]
        self.assertIsInstance(SAMApiConnection(**manifest.model_dump()), SAMApiConnection)

    def test_manifest_initialization(self):
        """Test that the broker can be initialized from a manifest."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMApiConnectionBroker)

    def test_to_json(self):
        """Test that the broker can serialize itself to JSON."""
        self.assertIsInstance(json.loads(json.dumps(self.broker.to_json())), dict)

    def test_manifest_to_django_orm(self):
        """Test that the manifest converts to a serializable Django ORM dict."""
        orm_dict = self.broker.manifest_to_django_orm()
        self.assertIsInstance(orm_dict, dict)
        manifest = required(self.broker.manifest, "broker.manifest")
        self.assertEqual(orm_dict.get("base_url"), manifest.spec.connection.baseUrl)

    def test_secrets(self):
        """Test that the api key and proxy password secrets resolve to the class's Secrets."""
        api_key_secret = required(self.broker.api_key_secret, "broker.api_key_secret")
        proxy_password_secret = required(self.broker.proxy_password_secret, "broker.proxy_password_secret")
        self.assertEqual(api_key_secret.name, self.test_secret_name)
        self.assertEqual(proxy_password_secret.name, self.test_proxy_secret_name)

    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_example_manifest(response))

    def test_apply_get_describe_delete(self):
        """Test apply(), then get(), describe() and delete() of the applied connection."""
        self.apply_manifest()
        connection = self.broker.connection
        self.assertIsInstance(connection, ApiConnection)
        assert connection is not None
        manifest = required(self.broker.manifest, "broker.manifest")
        proxy_password = required(connection.proxy_password, "connection.proxy_password")
        self.assertEqual(connection.name, manifest.metadata.name)
        self.assertEqual(connection.base_url, manifest.spec.connection.baseUrl)
        self.assertEqual(connection.timeout, manifest.spec.connection.timeout)
        self.assertEqual(connection.proxy_host, manifest.spec.connection.proxyHost)
        self.assertEqual(proxy_password.name, self.test_proxy_secret_name)
        self.assertEqual(set(manifest.metadata.tags or []), set(connection.tags_list))

        # applying a second time updates the existing connection.
        self.apply_manifest()

        response = self.broker.get(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertTrue(self.validate_get(response))

        response = self.broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content.decode())
        self.assertIn("data", data)

        self.assertIsInstance(self.broker.dependencies(), list)

        response = self.broker.delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(
            ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).exists()
        )

    def test_describe_never_shows_a_secrets_value(self):
        """
        Test that a manifest built from the database names the connection's Secrets, and describe() shows no value.

        It once carried the api key and the proxy password, decrypted: describe() showed them to anyone who
        could describe the connection, and apply() read them back as the names of Secrets.
        """
        self.apply_manifest()
        connection = required(self.broker.connection, "broker.connection")
        broker = self.SAMBrokerClass(self.request, name=connection.name, kind=self.broker.kind)
        manifest = required(broker.manifest, "broker.manifest")
        self.assertEqual(manifest.spec.connection.apiKey, self.test_secret_name)
        self.assertEqual(manifest.spec.connection.proxyPassword, self.test_proxy_secret_name)
        response = broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        described = json.loads(response.content.decode())["data"]["spec"]["connection"]
        for field, name, value in (
            ("apiKey", self.test_secret_name, self.test_secret_value),
            ("proxyPassword", self.test_proxy_secret_name, self.test_proxy_secret_value),
        ):
            self.assertNotEqual(name, value, f"the test Secret's value must differ from its name: {field}")
            self.assertEqual(described[field], name, field)
            self.assertNotEqual(described[field], value, field)

    def test_apply_unchanged_manifest_does_not_save(self):
        """Test that re-applying an unchanged manifest leaves the row alone, and that a changed field is saved."""
        self.apply_manifest()
        self.addCleanup(ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).delete)
        with patch.object(ApiConnection, "save") as save:
            self.apply_manifest()
        save.assert_not_called()

        connection = required(self.broker.connection, "broker.connection")
        connection.timeout = required(connection.timeout, "connection.timeout") + 1
        connection.save()
        self.apply_manifest()
        connection.refresh_from_db()
        manifest = required(self.broker.manifest, "broker.manifest")
        self.assertEqual(connection.timeout, manifest.spec.connection.timeout)

    def test_apply_logs_field_names_not_values(self):
        """Test that applying a changed field logs the field's name, never its value, e.g. a proxy host (#1143)."""
        self.apply_manifest()
        self.addCleanup(ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).delete)
        connection = required(self.broker.connection, "broker.connection")
        manifest = required(self.broker.manifest, "broker.manifest")
        proxy_host = required(manifest.spec.connection.proxyHost, "spec.connection.proxyHost")
        connection.proxy_host = f"stale-{self.hash_suffix}.example.com"
        connection.save()
        with patch("smarter.apps.backoffice.connection.manifest.brokers.api_connection.logger") as mock_logger:
            self.apply_manifest()
        connection.refresh_from_db()
        self.assertEqual(connection.proxy_host, proxy_host)
        logged = str(mock_logger.mock_calls)
        self.assertIn("proxy_host", logged)
        self.assertNotIn(proxy_host, logged)
        self.assertNotIn("stale-", logged)

    def test_not_implemented(self):
        """Test that deploy(), undeploy(), prompt() and logs() are not implemented."""
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.prompt, self.broker.logs):
            with self.assertRaises(SAMBrokerNotImplementedError):
                method(self.request, **self.kwargs)

    def test_base_class_abstract_properties(self):
        """Test that the base broker's ORMModelClass and connection must be implemented by a subclass."""
        with self.assertRaises(NotImplementedError):
            SAMConnectionBaseBroker.ORMModelClass.fget(self.broker)  # type: ignore[attr-defined]
        with self.assertRaises(NotImplementedError):
            SAMConnectionBaseBroker.connection.fget(self.broker)  # type: ignore[attr-defined]
        self.assertIn("SAMConnectionBaseBroker", SAMConnectionBaseBroker.formatted_class_name.fget(self.broker))  # type: ignore[attr-defined]

    def test_base_class_apply_updates_metadata(self):
        """Test that the base broker's apply() restores the manifest's metadata onto the connection."""
        self.apply_manifest()
        self.addCleanup(ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).delete)
        connection = self.broker.connection
        self.assertIsNotNone(connection)
        connection.description = "a stale description"  # type: ignore[union-attr]

        SAMConnectionBaseBroker.apply(self.broker, self.request, **self.kwargs)

        connection.refresh_from_db()  # type: ignore[union-attr]
        self.assertEqual(connection.description, self.broker.manifest.metadata.description)  # type: ignore[union-attr]
        self.assertEqual(set(self.broker.manifest.metadata.tags or []), set(connection.tags_list))  # type: ignore[union-attr]

    def test_base_class_apply_refuses_another_users_connection(self):
        """Test that the base broker's apply() refuses a connection that the user doesn't own."""
        self.apply_manifest()
        connections = ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile)
        self.addCleanup(connections.delete)
        connections.update(sharing="shared")
        with patch.multiple(
            SAMApiConnectionBroker,
            user=PropertyMock(return_value=self.non_admin_user),
            user_profile=PropertyMock(return_value=self.non_admin_user_profile),
        ):
            broker = SAMApiConnectionBroker(request=self.request, manifest=self.manifest_data)
            with self.assertRaises(SAMBrokerPermissionError):
                SAMConnectionBaseBroker.apply(broker, self.request, **self.kwargs)

    def test_sam_connection_metadata_and_status(self):
        """Test that the common metadata and status are built from the applied connection."""
        self.apply_manifest()
        self.addCleanup(ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).delete)
        metadata = self.broker.sam_connection_metadata()
        self.assertEqual(metadata.name, "test_api_connection")  # type: ignore[union-attr]
        status = self.broker.sam_connection_status()
        self.assertEqual(status.account_number, self.account.account_number)  # type: ignore[union-attr]

    def patch_property(self, name: str, value) -> None:
        patcher = patch.object(SAMApiConnectionBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_manifest_branches(self):
        """Test a cached manifest of the wrong type, and no manifest without manifest data or connection."""
        broker = self.broker
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]
        with self.assertRaises(SAMConnectionBrokerError):
            _ = broker.manifest
        broker._manifest = None
        self.patch_property("manifest_data", None)
        self.patch_property("connection", None)
        self.assertIsNone(broker.manifest)

    def test_get_serialization_failure(self):
        """Test that a connection that can't be serialized fails get()."""
        self.apply_manifest()
        self.addCleanup(ApiConnection.objects.filter(name="test_api_connection", user_profile=self.user_profile).delete)

        def serializer(*args, **kwargs):
            """A serializer that fails for an ApiConnection, but not for the column titles."""
            if args:
                raise RuntimeError("broken")
            return MagicMock()

        self.patch_property("SerializerClass", serializer)
        with patch.object(SAMApiConnectionBroker, "get_model_titles", return_value=[]):
            with self.assertRaises(SAMConnectionBrokerError):
                self.broker.get(self.request, name="test_api_connection")
