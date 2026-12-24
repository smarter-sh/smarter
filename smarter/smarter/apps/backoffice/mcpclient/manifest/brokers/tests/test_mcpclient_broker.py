# pylint: disable=wrong-import-position
"""
Test SAMMCPClientBroker.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import os
from unittest import mock

from django.http import HttpRequest

from smarter.apps.backoffice.connection.tests.factories import secret_factory
from smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient import (
    SAMMCPClientBroker,
    SAMMCPClientBrokerError,
)
from smarter.apps.backoffice.mcpclient.manifest.models.mcpclient.model import (
    SAMMCPClient,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient, MCPConnectionStatus
from smarter.apps.backoffice.mcpclient.tests.base_classes import (
    TestMCPClientQueuedTasksMixin,
)
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.parsing import parse_manifest

logger = logging.getSmarterLogger(__name__)

TOKEN_SECRET_NAME = "test_mcpclient_token"
"""The credentials Secret named by ./data/mcpclient-bearer.yaml."""
TOKEN_VALUE = "test-mcpclient-token-value"


# pylint: disable=too-many-public-methods
class TestSmarterMCPClientBroker(TestSAMBrokerBaseClass, TestMCPClientQueuedTasksMixin):
    """
    Test the Smarter SAMMCPClientBroker.

    Saving an MCPClient queues a Celery refresh task. It is mocked, so that the
    tests do not depend on the Celery worker, nor contact the MCP server.
    """

    token_secret: Secret

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.token_secret = secret_factory(user_profile=cls.user_profile, name=TOKEN_SECRET_NAME, value=TOKEN_VALUE)

    @classmethod
    def tearDownClass(cls):
        try:
            MCPClient.objects.filter(user_profile__account=cls.account).delete()
            cls.token_secret.delete()
        # pylint: disable=W0718
        except Exception:
            pass
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._broker_class = SAMMCPClientBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("mcpclient.yaml")
        self.refresh = self.mcpclient_tasks["refresh_mcpclient"]
        self.addCleanup(MCPClient.objects.filter(user_profile=self.user_profile).delete)

    @property
    def SAMBrokerClass(self) -> type[SAMMCPClientBroker]:
        return SAMMCPClientBroker

    @property
    def broker(self) -> SAMMCPClientBroker:
        return super().broker  # type: ignore

    def broker_for(self, filename: str) -> SAMMCPClientBroker:
        """Return a broker for a manifest in ./data."""
        with open(self.get_data_full_filepath(filename), encoding="utf-8") as f:
            manifest_data = parse_manifest(f.read())
        return SAMMCPClientBroker(request=self.request, manifest=manifest_data)

    def test_setup(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)
        self.assertIsInstance(self.request, HttpRequest)
        self.assertIsInstance(self.broker, SAMMCPClientBroker)

    def test_broker_initialization(self):
        """Test the broker's kind and model classes."""
        self.assertEqual(self.broker.kind, "MCPClient")
        self.assertIs(self.broker.ORMModelClass, MCPClient)
        self.assertIsInstance(self.broker.manifest, SAMMCPClient)
        self.assertTrue(self.broker.ready)

    def test_mcpclient_is_not_created_lazily(self):
        """Test that reading the broker's mcpclient property does not create an MCPClient."""
        self.assertIsNone(self.broker.mcpclient)
        self.assertFalse(MCPClient.objects.filter(user_profile=self.user_profile, name="test_mcpclient").exists())

    def test_example_manifest(self):
        """Test that example_manifest() returns a valid manifest."""
        response = self.broker.example_manifest(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        manifest = SAMMCPClient(**data)
        self.assertEqual(manifest.spec.config.authType, "bearer_token")

    def test_apply(self):
        """Test that apply() creates the MCPClient, and queues a refresh."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        mcpclient = MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient")
        self.assertEqual(mcpclient.transport, "http")
        self.assertEqual(mcpclient.endpoint_url, "https://mcp.example.com/mcp")
        self.assertEqual(mcpclient.headers, {"X-Client-Id": "smarter-tests"})
        self.assertEqual(mcpclient.allowed_tools, ["echo", "add_*", "fail"])
        self.assertEqual(mcpclient.allowed_resources, ["docs://test/*"])
        self.assertEqual(mcpclient.priority, 10)
        self.assertEqual(mcpclient.status, MCPConnectionStatus.UNCONFIGURED)
        self.assertEqual(sorted(mcpclient.tags_list), ["mcpclient", "test"])
        self.refresh.delay.assert_called_once_with(mcpclient.pk)

    def test_apply_updates(self):
        """Test that applying again updates the MCPClient, rather than creating another."""
        self.broker.apply(self.request, **self.kwargs)
        first = MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient")
        self.broker_for("mcpclient.yaml").apply(self.request, **self.kwargs)
        self.assertEqual(MCPClient.objects.filter(user_profile=self.user_profile, name="test_mcpclient").count(), 1)
        self.assertEqual(MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient").pk, first.pk)

    def test_apply_credentials(self):
        """Test that apply() resolves the credentials Secret by name."""
        broker = self.broker_for("mcpclient-bearer.yaml")
        broker.apply(self.request, **self.kwargs)
        mcpclient = MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient_bearer")
        self.assertEqual(mcpclient.auth_type, "bearer_token")
        self.assertEqual(mcpclient.credentials, self.token_secret)

    def test_apply_missing_secret(self):
        """Test that apply() fails if the credentials Secret does not exist."""
        broker = self.broker_for("mcpclient-bearer.yaml")
        with mock.patch(
            "smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient.Secret.objects.filter"
        ) as secret_filter:
            secret_filter.return_value.first.return_value = None
            secret_filter.return_value.with_read_permission_for.return_value.order_by.return_value.first.return_value = (
                None
            )
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.apply(self.request, **self.kwargs)
        self.assertFalse(MCPClient.objects.filter(name="test_mcpclient_bearer").exists())

    def test_apply_oauth(self):
        """Spec.config.oauth is saved in the oauth field, and describe() renders it again."""
        self.broker_for("mcpclient-oauth.yaml").apply(self.request, **self.kwargs)
        mcpclient = MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient_oauth")
        self.assertEqual(
            mcpclient.oauth,
            {"config": {"scope": "read write", "clientId": None, "clientSecret": None}, "server": None},
        )
        response = self.broker_for("mcpclient-oauth.yaml").describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        self.assertEqual(
            data["spec"]["config"]["oauth"], {"scope": "read write", "clientId": None, "clientSecret": None}
        )

    def test_apply_keeps_an_authorization(self):
        """Applying the same OAuth settings keeps what an authorization learned; new settings forget it."""
        self.broker_for("mcpclient-oauth.yaml").apply(self.request, **self.kwargs)
        mcpclient = MCPClient.objects.get(user_profile=self.user_profile, name="test_mcpclient_oauth")
        server = {
            "resource": "https://mcp.example.com/mcp",
            "issuer": "https://auth.example.com/",
            "authorizationEndpoint": "https://auth.example.com/authorize",
            "tokenEndpoint": "https://auth.example.com/token",
            "clientId": "registered-client",
        }
        oauth = {**mcpclient.oauth, "server": server}
        MCPClient.objects.filter(pk=mcpclient.pk).update(oauth=oauth)
        self.broker_for("mcpclient-oauth.yaml").apply(self.request, **self.kwargs)
        mcpclient.refresh_from_db()
        self.assertEqual(mcpclient.oauth["server"]["clientId"], "registered-client")
        # the saved settings differ from the manifest's, as after an edit of spec.config.oauth.scope.
        other_settings = {"config": {"scope": "read", "clientId": None, "clientSecret": None}, "server": server}
        MCPClient.objects.filter(pk=mcpclient.pk).update(oauth=other_settings)
        self.broker_for("mcpclient-oauth.yaml").apply(self.request, **self.kwargs)
        mcpclient.refresh_from_db()
        self.assertIsNone(mcpclient.oauth["server"])
        self.assertEqual(mcpclient.oauth["config"]["scope"], "read write")

    def test_describe_without_oauth(self):
        """An MCPClient without OAuth settings describes no spec.config.oauth."""
        self.broker_for("mcpclient-bearer.yaml").apply(self.request, **self.kwargs)
        response = self.broker_for("mcpclient-bearer.yaml").describe(self.request, **self.kwargs)
        data = json.loads(response.content)["data"]
        self.assertIsNone(data["spec"]["config"]["oauth"])

    def test_describe(self):
        """Test that describe() renders the MCPClient, with the credentials Secret's name, never its value."""
        self.broker_for("mcpclient-bearer.yaml").apply(self.request, **self.kwargs)
        broker = self.broker_for("mcpclient-bearer.yaml")
        response = broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        data = json.loads(response.content)["data"]
        self.assertEqual(data["spec"]["config"]["credentials"], TOKEN_SECRET_NAME)
        self.assertEqual(data["status"]["connectionStatus"], MCPConnectionStatus.UNCONFIGURED)
        self.assertNotIn(TOKEN_VALUE, response.content.decode())
        # the description is a valid manifest
        SAMMCPClient(**data)

    def test_describe_status(self):
        """Test that describe() reports the last connection."""
        self.broker.apply(self.request, **self.kwargs)
        MCPClient.objects.filter(user_profile=self.user_profile, name="test_mcpclient").update(
            status=MCPConnectionStatus.CONNECTED,
            server_name="test-server",
            tools=["echo"],
            protocol_version="2025-11-25",
        )
        response = self.broker_for("mcpclient.yaml").describe(self.request, **self.kwargs)
        status = json.loads(response.content)["data"]["status"]
        self.assertEqual(status["connectionStatus"], MCPConnectionStatus.CONNECTED)
        self.assertEqual(status["serverName"], "test-server")
        self.assertEqual(status["tools"], ["echo"])

    def test_describe_not_found(self):
        """Test that describe() fails for an MCPClient that does not exist."""
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **self.kwargs)

    def test_get(self):
        """Test that get() lists the MCPClient, with its credentials as a name."""
        self.broker_for("mcpclient-bearer.yaml").apply(self.request, **self.kwargs)
        response = self.broker.get(self.request)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        items = json.loads(response.content)["data"]["data"]["items"]
        item = next(item for item in items if item["name"] == "test_mcpclient_bearer")
        self.assertEqual(item["credentials"], TOKEN_SECRET_NAME)
        self.assertNotIn(TOKEN_VALUE, response.content.decode())

    def test_delete(self):
        """Test that delete() deletes the MCPClient."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker_for("mcpclient.yaml").delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        self.assertFalse(MCPClient.objects.filter(user_profile=self.user_profile, name="test_mcpclient").exists())

    def test_delete_not_found(self):
        """Test that delete() fails for an MCPClient that does not exist."""
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.delete(self.request, **self.kwargs)

    def test_not_implemented(self):
        """Test that deploy, undeploy and prompt are not implemented."""
        for method in (self.broker.deploy, self.broker.undeploy, self.broker.prompt):
            with self.subTest(method=method.__name__):
                with self.assertRaises((SAMBrokerNotImplementedError, SAMBrokerError)):
                    method(self.request, **self.kwargs)

    def patch_property(self, name: str, value) -> None:
        patcher = mock.patch.object(SAMMCPClientBroker, name, new_callable=mock.PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMMCPClientBrokerError(message="x", thing="MCPClient")
        self.assertEqual(error.get_formatted_err_message, "Smarter API MCPClient Manifest Broker Error")

    def test_get_by_name_and_serialization_failure(self):
        """Test that get() filters by name, and reports a serialization failure."""
        self.broker.apply(self.request, **self.kwargs)
        response = self.broker.get(self.request, name="test_mcpclient")
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        with mock.patch(
            "smarter.apps.backoffice.mcpclient.manifest.brokers.mcpclient.MCPClientSerializer",
            side_effect=RuntimeError("broken"),
        ):
            with self.assertRaises(SAMMCPClientBrokerError):
                self.broker.get(self.request, name="test_mcpclient")

    def test_without_a_manifest_or_user_profile(self):
        """Test the broker's refusals without a manifest, a user profile, or a name."""
        broker = self.broker
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]
        with self.assertRaises(SAMMCPClientBrokerError):
            _ = broker.manifest
        broker._manifest = None
        broker._mcpclient = None
        self.patch_property("manifest", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.manifest_to_django_orm()
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.apply(self.request, **self.kwargs)
        self.patch_property("user_profile", None)
        self.assertIsNone(broker.mcpclient)
        self.assertIsNone(broker.resolve_secret(None))
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.resolve_secret("any_secret")
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.get(self.request)
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.django_orm_to_manifest_dict()
