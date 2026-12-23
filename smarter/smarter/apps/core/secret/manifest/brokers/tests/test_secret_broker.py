# pylint: disable=wrong-import-position
"""Test SAMSecretBroker."""

import os

from django.http import HttpRequest

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.secret.manifest.brokers.secret import SAMSecretBroker
from smarter.apps.core.secret.manifest.models.secret.metadata import SAMSecretMetadata
from smarter.apps.core.secret.manifest.models.secret.model import SAMSecret
from smarter.apps.core.secret.manifest.models.secret.spec import (
    SAMSecretSpec,
    SAMSecretSpecConfig,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import (
    factory_secret_teardown,
    secret_factory,
)
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)

logger = logging.getSmarterLogger(__name__)


class TestSmarterSecretBroker(TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMSecretBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    def setUp(self):
        """
        Test-level setup.

        Before we delve into the actual unit tests, we need to
        ensure that our test environment is properly configured and that we
        can initialize the precursors for testing the SAMSecretBroker.
        """
        super().setUp()
        self._broker_class = SAMSecretBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("secret.yaml")

        logger.debug(
            "completed test-level setup with the %s manifest",
            self.manifest_data["metadata"]["name"],
        )

    @property
    def ready(self) -> bool:
        """Return True if the broker is ready."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMSecretBroker]:
        """Return the SAMSecretBroker class definition for this test."""
        return SAMSecretBroker

    @property
    def broker(self) -> SAMSecretBroker:
        return super().broker  # type: ignore[return-value]

    def test_setup(self):
        """Verify that setup initialized the broker correctly."""
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSecretBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSecretBroker)
        logger.debug("SAMSecretBroker initialized successfully for testing.")

    def test_ready(self):
        """Test that the test setup is ready."""
        self.assertTrue(self.ready)

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_sam_broker_initialization(self):
        """Test that the SAMSecretBroker initializes correctly."""
        # Verify that our SAM manifest is capable of initializing the SAM Model.
        manifest_metadata = self.manifest_data["metadata"]
        assert manifest_metadata is not None
        metadata = {**manifest_metadata}
        manifest_spec = self.manifest_data["spec"]
        assert manifest_spec is not None
        logger.debug("loading manifest spec: %s", manifest_spec)
        spec = {
            "config": SAMSecretSpecConfig(**manifest_spec["config"]),
        }
        SAMSecret(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMSecretMetadata(**metadata),
            spec=SAMSecretSpec(**spec),
        )

    def test_broker_initialization(self):
        """Test that the broker initializes with required properties."""
        broker: SAMSecretBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSecretBroker)
        self.assertEqual(broker.kind, "Secret")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "Secret")

    def test_initialization_from_class(self):
        """Test initialization of SAMSecretBroker from class."""
        self.assertIsInstance(self.manifest_data, dict)
        broker: SAMSecretBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSecretBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test to_json method returns JSON serializable output."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the manifest property can initialize the broker and model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSecretBroker)

    def test_manifest_model_initialization(self):
        """Test that the manifest property can initialize a SAMSecret model."""
        manifest = self.broker.manifest
        assert manifest is not None
        sam_secret = SAMSecret(**manifest.model_dump())
        self.assertIsInstance(sam_secret, SAMSecret)

    def test_formatted_class_name(self):
        """Test formatted_class_name returns a string containing SAMSecretBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMSecretBroker", name)

    def test_kind_property(self):
        """Test kind property returns 'Secret'."""
        self.assertEqual(self.broker.kind, "Secret")

    def test_manifest_property(self):
        """Test manifest property returns a SAMSecret or None if not ready."""
        try:
            _ = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")

    def test_manifest_to_django_orm(self):
        """Test manifest_to_django_orm returns a dict."""
        if self.broker.manifest:
            orm_dict = self.broker.manifest_to_django_orm()
            self.assertIsInstance(orm_dict, dict)

    def test_django_orm_to_manifest_dict(self):
        """Test django_orm_to_manifest_dict returns a dict or raises if manifest is not set."""
        if self.broker.manifest:
            manifest_dict = self.broker.django_orm_to_manifest_dict()
            self.assertIsInstance(manifest_dict, dict)

    def test_example_manifest(self):
        """
        Test example_manifest method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """
        Test get method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_get_never_returns_the_secret_value(self):
        """Test that get() returns neither the secret's value nor its ciphertext, in its items or its titles (#1159)."""
        secret = secret_factory(
            user_profile=self.user_profile,
            name=f"get_secret_{self.hash_suffix}",
            description="a secret that get() lists",
            value="a-value-get-must-not-return",
        )
        self.addCleanup(factory_secret_teardown, secret)

        kwargs = {"name": secret.name}
        response = self.broker.get(self.request, **kwargs)
        self.assertTrue(self.validate_get(response))

        response_json = json.loads(response.content.decode("utf-8"))
        data = response_json["data"]["data"]
        items = data["items"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["name"], secret.name)
        self.assertNotIn("encryptedValue", item)
        self.assertNotIn("value", item)

        title_names = []
        for title in data["titles"]:
            title_names.append(title["name"])
        self.assertIn("name", title_names)
        self.assertNotIn("encryptedValue", title_names)

        response_text = response.content.decode("utf-8")
        self.assertNotIn("a-value-get-must-not-return", response_text)
        encrypted_value = bytes(secret.encrypted_value).decode("utf-8")
        self.assertNotIn(encrypted_value, response_text)

    def test_apply(self):
        """
        Test apply method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)

        manifest = self.broker.manifest
        assert manifest is not None
        secret = self.broker.secret
        assert secret is not None

        # metadata fields
        self.assertEqual(manifest.metadata.name, secret.name)
        self.assertEqual(manifest.metadata.version, secret.version)
        self.assertEqual(manifest.metadata.description, secret.description)

        # verify that user_profile.tags (TaggableManager) contains the same tags.
        manifest_tags = set(manifest.metadata.tags or [])
        django_orm_tags = set(secret.tags_list) if secret.tags else set()
        self.assertEqual(manifest_tags, django_orm_tags)

        # manifest.metadata.annotations is a map of keys to string values.
        # verify that user_profile.annotations holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_annotations = sort_annotations(manifest.metadata.annotations or [])
        account_annotations = sort_annotations(secret.annotations or [])
        self.assertEqual(
            manifest_annotations,
            account_annotations,
            f"Account annotations do not match manifest annotations. manifest: {manifest_annotations}, account: {account_annotations}",
        )

        # spec fields
        self.assertEqual(manifest.spec.config.value, secret.get_secret(update_last_accessed=False))
        self.assertEqual(manifest.spec.config.expiration_date, secret.expires_at)

    def test_apply_does_not_overwrite_platform_secret(self):
        """Test that apply() creates the user's own Secret when the Smarter platform admin already owns a Secret of the same name, leaving the platform's untouched."""
        manifest = self.broker.manifest
        assert manifest is not None
        name = manifest.metadata.name
        Secret.objects.filter(user_profile=self.user_profile, name=name).delete()
        platform_secret = secret_factory(
            user_profile=smarter_cached_objects.smarter_admin_user_profile,
            name=name,
            description="platform secret",
            value="platform-value",
        )
        self.addCleanup(factory_secret_teardown, platform_secret)

        response = self.broker.apply(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))

        secret = Secret.objects.get(user_profile=self.user_profile, name=name)
        self.assertNotEqual(secret.id, platform_secret.id)
        self.assertEqual(secret.get_secret(update_last_accessed=False), manifest.spec.config.value)
        platform_secret.refresh_from_db()
        self.assertEqual(platform_secret.user_profile, smarter_cached_objects.smarter_admin_user_profile)
        self.assertEqual(platform_secret.get_secret(update_last_accessed=False), "platform-value")

    def test_describe(self):
        """
        Stub: test describe method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.apply(self.request, **self.kwargs)

        manifest = self.broker.manifest
        assert manifest is not None
        kwargs = {
            "name": manifest.metadata.name,
        }
        response = self.broker.describe(self.request, kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

    def test_delete(self):
        """Stub: test delete method."""

    def test_deploy(self):
        """
        Test deploy method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """
        Test undeploy method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """Test prompt method raises not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_delete_secret_not_found(self):
        """Test delete method raises not found for missing secret."""

    def test_describe_secret_not_found(self):
        """Test describe method raises not found for missing secret."""
        # the broker's user is immutable, so ask for a secret that does not exist instead.
        kwargs = {**self.kwargs, "name": f"nonexistent_secret_{self.hash_suffix}"}
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **kwargs)

    def test_logs_returns_ok(self):
        """Stub: test logs method returns ok response."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)
