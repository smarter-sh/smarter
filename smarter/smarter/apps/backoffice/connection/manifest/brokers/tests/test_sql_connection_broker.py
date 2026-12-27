# pylint: disable=wrong-import-position
"""Test SAMSqlConnectionBroker."""

import copy
import os
from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from pydantic_core import ValidationError
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.backoffice.api.v1.cli.views.base import http_status_for_exception
from smarter.apps.backoffice.connection.manifest.brokers import SAMConnectionBrokerError
from smarter.apps.backoffice.connection.manifest.brokers.sql_connection import (
    SAMSqlConnectionBroker,
)
from smarter.apps.backoffice.connection.manifest.models.common.connection.metadata import (
    SAMConnectionCommonMetadata,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.model import (
    SAMSqlConnection,
)
from smarter.apps.backoffice.connection.manifest.models.sql_connection.spec import (
    SAMSqlConnectionSpec,
)
from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.core.secret.models import Secret
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerPermissionError,
)
from smarter.lib.typing import SmarterDictType, required

from .base_classes.connection_base import TestSmarterConnectionBrokerBase

logger = logging.getSmarterLogger(__name__)


class TestSmarterSqlConnectionBroker(TestSmarterConnectionBrokerBase):
    """
    Test the Smarter SAMSqlConnectionBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    def setUp(self):
        super().setUp()
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._broker_class = SAMSqlConnectionBroker
        self._manifest_filespec = self.get_data_full_filepath("sql-connection.yaml")

    @property
    def ready(self) -> bool:
        if not super().ready:
            return False
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        return True

    @property
    def SAMBrokerClass(self) -> type[SAMSqlConnectionBroker]:
        return SAMSqlConnectionBroker

    @property
    def broker(self) -> SAMSqlConnectionBroker:
        return super().broker  # type: ignore

    def apply_connection(self) -> SqlConnection:
        """Apply the fixture's manifest, which creates its SqlConnection if there is none yet, and return it."""
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        connection = required(self.broker.connection, "broker.connection")
        return connection

    def manifest_for_a_new_connection(self, **connection_fields) -> SmarterDictType:
        """
        A copy of the fixture's manifest, for a SqlConnection that doesn't exist yet.

        :param connection_fields: The ``spec.connection`` fields to replace, e.g. ``password``.
        """
        manifest_data = copy.deepcopy(self.manifest_data)
        manifest_data["metadata"]["name"] = f"new_sql_connection_{self.hash_suffix}"
        manifest_data["spec"]["connection"].update(connection_fields)
        return manifest_data

    def test_setup(self):
        """
        Test that the test setup is correct.

        1. ready property is True.
        2. non_admin_user_profile is initialized.
        3. manifest_data is an instance of SmarterDictType with valid json_data and yaml_data.
        4. request is an instance of HttpRequest.
        5. broker is an instance of SAMSqlConnectionBroker.
        """
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSqlConnectionBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSqlConnectionBroker)
        logger.info("SAMSqlConnectionBroker initialized successfully for testing.")

    def test_immutability(self):
        """Test that any property of any Pydantic broker model are immutable."""
        # each assignment below is deliberately to a read-only property or a frozen field, to test that it fails.
        with self.assertRaises(AttributeError):
            self.broker.kind = "NewKind"  # type: ignore[misc]
        manifest = required(self.broker.manifest, "broker.manifest")
        with self.assertRaises(ValidationError):
            manifest.metadata.name = "NewManifestName"  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            manifest.metadata.annotations = []  # type: ignore[misc, assignment]
        with self.assertRaises(ValidationError):
            manifest.metadata.tags = []  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            manifest.spec.connection.database = "NewDatabaseName"  # type: ignore[misc]

    def test_ready(self):
        """Test that the test setup is correct."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """Test that the SAMSqlConnection model can be initialized from the manifest data."""
        metadata = {**required(self.manifest_data["metadata"], "manifest_data.metadata")}
        logger.info("loading manifest spec: %s", self.manifest_data["spec"])
        SAMSqlConnection(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMConnectionCommonMetadata(**metadata),
            spec=SAMSqlConnectionSpec(**required(self.manifest_data["spec"], "manifest_data.spec")),
        )

    def test_broker_initialization(self):
        """
        Test that the SAMSqlConnectionBroker can be initialized from the request and its manifest data.

        1. broker is an instance of SAMSqlConnectionBroker.
        2. broker.kind is "SqlConnection".
        3. broker.ORMModelClass is SAMSqlConnection.
        """
        broker: SAMSqlConnectionBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSqlConnectionBroker)
        self.assertEqual(broker.kind, "SqlConnection")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "SqlConnection")

    def test_initialization_from_class(self):
        """Test that the SAMSqlConnectionBroker can be initialized from SAMBrokerClass."""
        broker: SAMSqlConnectionBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSqlConnectionBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test that SAMSqlConnectionBroker can serialize itself to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the SAMSqlConnectionBroker can be initialized from a manifest."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSqlConnectionBroker)

    def test_manifest_model_initialization(self):
        """Test that the SAMSqlConnection can be initialized from a json dump of the manifest model."""
        manifest = required(self.broker.manifest, "broker.manifest")
        sql_connection = SAMSqlConnection(**manifest.model_dump())
        self.assertIsInstance(sql_connection, SAMSqlConnection)

    def test_formatted_class_name(self):
        """Test that the formatted_class_name property returns the correct value."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMSqlConnectionBroker", name)

    def test_kind_property(self):
        """Test that the kind property returns "SqlConnection"."""
        self.assertEqual(self.broker.kind, "SqlConnection")

    def test_manifest_property(self):
        """Test that the manifest property returns a SAMSqlConnection instance."""
        try:
            manifest = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")
        self.assertIsInstance(manifest, SAMSqlConnection)

        # we should be able to round-trip the manifest model.
        assert manifest is not None
        SAMSqlConnection(**manifest.model_dump())

    def test_manifest_to_django_orm(self):
        """Test that we can convert the Django spec ORM to a Pydantic manifest spec."""
        orm_dict = self.broker.manifest_to_django_orm()
        self.assertIsInstance(orm_dict, dict)

        # test serializibility
        self.assertIsInstance(json.loads(json.dumps(orm_dict)), dict)

    def test_connection(self):
        """Test that the connection property returns the SqlConnection that apply() created."""
        self.apply_connection()
        connection = self.broker.connection
        self.assertIsInstance(connection, SqlConnection)
        assert connection is not None
        self.assertTrue(connection.ready)

    def test_connection_only_reads(self):
        """Reading the connection of a manifest that was never applied creates nothing."""
        manifest_data = self.manifest_for_a_new_connection()
        name = manifest_data["metadata"]["name"]
        broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
        self.assertIsNone(broker.connection)
        self.assertFalse(SqlConnection.objects.filter(name=name).exists())

    def test_apply_creates_a_new_connection(self):
        """Applying a manifest for a SqlConnection that doesn't exist creates it, with its password Secret."""
        manifest_data = self.manifest_for_a_new_connection()
        name = manifest_data["metadata"]["name"]
        self.addCleanup(SqlConnection.objects.filter(name=name).delete)
        broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
        response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        connection = SqlConnection.objects.get(name=name)
        self.assertEqual(connection.user_profile, self.user_profile)
        password = required(connection.password, "connection.password")
        self.assertEqual(password.name, self.test_secret_name)
        self.assertEqual(broker.connection, connection)

    def test_apply_and_describe_without_a_port(self):
        """
        A SqlConnection whose manifest omits the port, or sets it to null, can be applied and described.

        A null port once raised an AttributeError in the manifest's validator. describe builds the manifest from the
        row, whose port is null in both cases, so it failed for a manifest that merely omitted the port too.
        """
        omitted = self.manifest_for_a_new_connection()
        del omitted["spec"]["connection"]["port"]
        null = self.manifest_for_a_new_connection(port=None)
        name = omitted["metadata"]["name"]
        self.addCleanup(SqlConnection.objects.filter(name=name).delete)
        for label, manifest_data in (("omitted", omitted), ("null", null)):
            with self.subTest(port=label):
                SqlConnection.objects.filter(name=name).delete()
                broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
                response = broker.apply(self.request, **self.kwargs)
                self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
                connection = SqlConnection.objects.get(name=name)
                self.assertIsNone(connection.port)
                self.assertEqual(connection.database_port, 3306)

                # a broker without manifest data builds the manifest from the row, as describe does.
                reader = self.SAMBrokerClass(self.request, name=name, kind="SqlConnection")
                self.assertIsNone(reader.manifest_data)
                response = reader.describe(self.request, name=name)
                self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
                described = json.loads(response.content)["data"]
                self.assertEqual(described["metadata"]["name"], name)
                self.assertIsNone(described["spec"]["connection"]["port"])

    def test_apply_logs_no_connection_settings(self):
        """
        Creating a SqlConnection logs its name, never its settings, e.g. its host or database user.

        It once logged the whole dict that it built the row from at INFO, with the database's host,
        name and user, and the password Secret, which Grafana Alloy redacted as credentials (#1143).
        """
        hostname = f"db-{self.hash_suffix}.example.com"
        username = f"user_{self.hash_suffix}"
        manifest_data = self.manifest_for_a_new_connection(hostname=hostname, username=username)
        name = manifest_data["metadata"]["name"]
        self.addCleanup(SqlConnection.objects.filter(name=name).delete)
        broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
        with patch("smarter.apps.backoffice.connection.manifest.brokers.sql_connection.logger") as mock_logger:
            response = broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        logged = str(mock_logger.mock_calls)
        self.assertIn(name, logged)
        self.assertNotIn(hostname, logged)
        self.assertNotIn(username, logged)
        self.assertNotIn("model_dump", logged)

    def test_apply_with_a_secret_that_does_not_exist(self):
        """
        Applying a new SqlConnection whose password or proxy password Secret doesn't exist is a 404, and creates nothing.

        It once answered 500, "This is a bug", and kept the new SqlConnection, without a password (#1142).
        """
        missing_secret = f"no_such_secret_{self.hash_suffix}"
        for field in ("password", "proxyPassword"):
            manifest_data = self.manifest_for_a_new_connection(**{field: missing_secret})
            name = manifest_data["metadata"]["name"]
            self.addCleanup(SqlConnection.objects.filter(name=name).delete)
            broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
            with self.subTest(field=field):
                with self.assertRaises(SAMBrokerNotFoundError) as context:
                    broker.apply(self.request, **self.kwargs)
                self.assertIn(missing_secret, str(context.exception))
                self.assertIn(f"spec.connection.{field}", str(context.exception))
                self.assertEqual(http_status_for_exception(context.exception), HTTPStatus.NOT_FOUND.value)
                self.assertFalse(SqlConnection.objects.filter(name=name).exists())
                self.assertIsNone(broker.connection)

    def test_failed_apply_of_an_existing_connection_keeps_it(self):
        """A failed apply of an existing SqlConnection rolls back its changes, and the broker reads it again."""
        connection = self.apply_connection()
        description = connection.description
        manifest_data = copy.deepcopy(self.manifest_data)
        manifest_data["metadata"]["description"] = "a description that the rollback undoes"
        broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
        with patch.object(SqlConnection, "save", side_effect=RuntimeError("the database went away")):
            with self.assertRaises(SAMConnectionBrokerError):
                broker.apply(self.request, **self.kwargs)
        connection.refresh_from_db()
        self.assertEqual(connection.description, description)
        reread = required(broker.connection, "broker.connection")
        self.assertEqual(reread.description, description)

    def test_new_connection_needs_a_user_profile(self):
        """A new SqlConnection must have a user profile to own it."""
        with patch.object(SAMSqlConnectionBroker, "user_profile", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMConnectionBrokerError):
                self.broker.new_connection()

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.apply_connection()
        self.assertTrue(self.broker.is_valid)

    def test_serializer(self):
        """Test that the serializer property returns a valid serializer instance."""
        self.assertEqual(self.broker.SerializerClass.__name__, "SqlConnectionSerializer")

    def test_password_secret(self):
        """Test that the password_secret property returns the correct value."""
        password_secret = self.broker.password_secret
        if password_secret is None:
            logger.info("No password secret set; skipping test_password_secret.")
            return None

        self.assertIsInstance(password_secret, Secret)
        manifest = required(self.broker.manifest, "broker.manifest")
        self.assertEqual(password_secret.name, manifest.spec.connection.password)
        self.assertEqual(password_secret.name, self.test_secret_name)
        self.assertEqual(password_secret.get_secret(), self.test_secret_value)

    def test_proxy_password_secret(self):
        """Test that the proxy_password_secret property returns the correct value."""
        proxy_password_secret = self.broker.proxy_password_secret
        if proxy_password_secret is None:
            logger.info("No proxy password secret set; skipping test_proxy_password_secret.")
            return None

        self.assertIsInstance(proxy_password_secret, Secret)
        manifest = required(self.broker.manifest, "broker.manifest")
        self.assertEqual(proxy_password_secret.name, manifest.spec.connection.proxyPassword)
        self.assertEqual(proxy_password_secret.name, self.test_proxy_secret_name)
        self.assertEqual(proxy_password_secret.get_secret(), self.test_proxy_secret_value)

    ###########################################################################
    # Brokered Method Tests
    ###########################################################################
    def test_example_manifest(self):
        """Test the example_manifest() generates a valid manifest response."""
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """Test the get() method returns a valid manifest response."""
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """Test the apply() method returns a valid manifest response."""
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)

        manifest = required(self.broker.manifest, "broker.manifest")
        connection = required(self.broker.connection, "broker.connection")

        # manifest.metadata.tags is a list of strings.
        # verify that account.tags (TaggableManager) contains the same tags.
        manifest_tags = set(manifest.metadata.tags or [])
        django_orm_tags = None
        if isinstance(connection.tags, (TaggableManager, _TaggableManager)):
            django_orm_tags = set(connection.tags_list) if connection.tags else set()
        elif isinstance(connection.tags, set):
            django_orm_tags = connection.tags
        elif isinstance(connection.tags, list):
            django_orm_tags = set(connection.tags)
        else:
            self.fail(f"connection.tags is of unexpected type: {type(connection.tags)}. Value: {connection.tags}")
        self.assertEqual(manifest_tags, django_orm_tags)

        # manifest.metadata.annotations is a map of keys to string values.
        # verify that the ORM instance holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_annotations = sort_annotations(manifest.metadata.annotations or [])
        orm_annotations = sort_annotations(connection.annotations or [])
        self.assertEqual(
            manifest_annotations,
            orm_annotations,
            f"SqlConnection annotations do not match manifest annotations. manifest: {manifest_annotations}, orm: {orm_annotations}",
        )

        self.assertEqual(
            manifest.metadata.name,
            getattr(connection, "name", None),
            f"SqlConnection name does not match manifest name. manifest: {manifest.metadata.name}, orm: {connection.name}",
        )
        self.assertEqual(
            manifest.metadata.description or "",
            getattr(connection, "description", "") or "",
            f"SqlConnection description does not match manifest description. manifest: {manifest.metadata.description}, orm: {connection.description}",
        )
        self.assertEqual(
            manifest.metadata.version or "",
            getattr(connection, "version", "") or "",
            f"SqlConnection version does not match manifest version. manifest: {manifest.metadata.version}, orm: {connection.version}",
        )

        # connection spec fields
        self.assertEqual(manifest.spec.connection.authenticationMethod, connection.authentication_method)
        self.assertEqual(manifest.spec.connection.dbEngine, connection.db_engine)
        self.assertEqual(manifest.spec.connection.database, connection.database)
        self.assertEqual(manifest.spec.connection.hostname, connection.hostname)
        self.assertEqual(manifest.spec.connection.port, connection.port)
        self.assertEqual(manifest.spec.connection.username, connection.username)
        self.assertEqual(
            manifest.spec.connection.password,
            connection.password.name if connection.password else None,
        )
        self.assertEqual(manifest.spec.connection.timeout, connection.timeout)
        self.assertEqual(manifest.spec.connection.useSsl, connection.use_ssl)
        self.assertEqual(manifest.spec.connection.sslCert, connection.ssl_cert)
        self.assertEqual(manifest.spec.connection.sslKey, connection.ssl_key)
        self.assertEqual(manifest.spec.connection.sslCa, connection.ssl_ca)
        self.assertEqual(manifest.spec.connection.proxyHost, connection.proxy_host)
        self.assertEqual(manifest.spec.connection.proxyPort, connection.proxy_port)
        self.assertEqual(manifest.spec.connection.proxyUsername, connection.proxy_username)
        self.assertEqual(
            manifest.spec.connection.proxyPassword,
            connection.proxy_password.name if connection.proxy_password else None,
        )
        self.assertEqual(manifest.spec.connection.sshKnownHosts, connection.ssh_known_hosts)
        self.assertEqual(manifest.spec.connection.poolSize, connection.pool_size)
        self.assertEqual(manifest.spec.connection.maxOverflow, connection.max_overflow)

    def test_describe_never_shows_a_secrets_value(self):
        """
        Test that a manifest built from the database names the connection's Secrets, and describe() shows no value.

        It once carried the database password and the SSH password, decrypted: describe() showed them to anyone
        who could describe the connection, and apply() read them back as the names of Secrets.
        """
        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        connection = required(self.broker.connection, "broker.connection")
        broker = self.SAMBrokerClass(self.request, name=connection.name, kind=self.broker.kind)
        manifest = required(broker.manifest, "broker.manifest")
        self.assertEqual(manifest.spec.connection.password, connection.password.name if connection.password else None)
        self.assertEqual(
            manifest.spec.connection.proxyPassword,
            connection.proxy_password.name if connection.proxy_password else None,
        )
        response = broker.describe(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        described = json.loads(response.content.decode())["data"]["spec"]["connection"]
        self.assertIsNotNone(connection.password)
        # the fixture has no proxy password: the ApiConnection broker's test covers proxyPassword.
        for field, secret in (("password", connection.password), ("proxyPassword", connection.proxy_password)):
            if secret is None:
                self.assertIsNone(described[field], field)
                continue
            value = secret.get_secret()
            self.assertNotEqual(secret.name, value, f"the test Secret's value must differ from its name: {field}")
            self.assertEqual(described[field], secret.name, field)
            self.assertNotEqual(described[field], value, field)

    def test_describe(self):
        """Test the describe() method returns a valid manifest response."""
        self.apply_connection()
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())

    def test_delete(self):
        pass

    def test_a_user_who_is_not_an_admin_cannot_change_another_users_connection(self):
        """A user who doesn't administer the account can't apply or delete a SqlConnection that someone else owns."""
        connection = self.apply_connection()
        self.assertEqual(connection.user_profile, self.user_profile)
        # the user sees the connection, and the Secrets that its manifest names.
        SqlConnection.objects.filter(pk=connection.pk).update(sharing="shared")
        Secret.objects.filter(user_profile=self.user_profile).update(sharing="shared")
        with patch.multiple(
            SAMSqlConnectionBroker,
            user=PropertyMock(return_value=self.non_admin_user),
            user_profile=PropertyMock(return_value=self.non_admin_user_profile),
        ):
            for command in ("apply", "delete"):
                broker = SAMSqlConnectionBroker(request=self.request, manifest=self.manifest_data)
                with self.subTest(command=command), self.assertRaises(SAMBrokerPermissionError):
                    getattr(broker, command)(self.request)
        self.assertTrue(SqlConnection.objects.filter(pk=connection.pk).exists())

    def test_deploy(self):
        """Test that deploy() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """Test that undeploy() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """Test that prompt() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_logs_returns_ok(self):
        """Test that logs() raises NotImplementedError."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)

    def test_cached_manifest_of_the_wrong_type(self):
        self.broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]  # pylint: disable=protected-access
        with self.assertRaises(SAMConnectionBrokerError):
            _ = self.broker.manifest

    def test_manifest_without_manifest_data_or_connection(self):
        """Without manifest data or an existing connection there's no manifest."""
        broker = self.broker
        broker._manifest = None  # pylint: disable=protected-access
        with patch.object(SAMSqlConnectionBroker, "manifest_data", new_callable=PropertyMock, return_value=None):
            with patch.object(SAMSqlConnectionBroker, "connection", new_callable=PropertyMock, return_value=None):
                self.assertIsNone(broker.manifest)

    def test_manifest_to_django_orm_secret_not_found(self):
        """A password Secret that the manifest names, but that the user can't read, is a 404."""
        with patch.object(SAMSqlConnectionBroker, "password_secret", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotFoundError):
                self.broker.manifest_to_django_orm()

    def test_manifest_to_django_orm_without_a_password(self):
        """A connection need not have a password: one that names no Secret has none."""
        manifest_data = self.manifest_for_a_new_connection(password=None)
        broker = self.SAMBrokerClass(self.request, manifest=manifest_data)
        orm_dict = broker.manifest_to_django_orm()
        self.assertIsNone(orm_dict["password"])
        self.assertIsNone(orm_dict["proxy_password"])

    def test_password_secret_not_found(self):
        """A password Secret that the user can't read is None."""
        broker = self.broker
        broker._password_secret = None  # pylint: disable=protected-access
        queryset = MagicMock()
        queryset.with_read_permission_for.return_value.first.return_value = None
        with patch.object(Secret.objects, "filter", return_value=queryset):
            self.assertIsNone(broker.password_secret)
