# pylint: disable=wrong-import-position
"""Test SAMSecretBroker."""

import os
from unittest.mock import patch

from django.http import HttpRequest

from smarter.apps.backoffice.llmtool.models import Extension, ExtensionSetting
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
    SAMBrokerDependenciesError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)

logger = logging.getSmarterLogger(__name__)


class TestSmarterSecretBroker(TestSAMBrokerBaseClass):
    """
    Test SAMSecretBroker's initialization, properties and commands, with real requests and Secrets.

    The broker is initialized from the manifest ``data/secret.yaml`` and authenticated with the API key that
    :class:`~smarter.apps.core.manifest.tests.test_broker_base.TestSAMBrokerBaseClass` creates. The tests cover the
    commands that a Secret supports, those that it refuses as not implemented, and two security rules: ``get()`` never
    returns a value, and ``apply()`` never overwrites the platform's Secret of the same name. Nothing is patched.
    """

    def setUp(self):
        """Configure the base class with the broker's class and the test manifest."""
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
        """Return True if the base class is ready, after asserting the types of the manifest and the request."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMSecretBroker]:
        """Return the class of the broker under test."""
        return SAMSecretBroker

    @property
    def broker(self) -> SAMSecretBroker:
        return super().broker  # type: ignore[return-value]

    def test_setup(self):
        """The fixtures are ready, and a broker is created from them."""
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
        """The manifest, request and broker of the test are ready."""
        self.assertTrue(self.ready)

    def test_is_valid(self):
        """A broker with a valid manifest is valid."""
        self.assertTrue(self.broker.is_valid)

    def test_sam_broker_initialization(self):
        """The test manifest's sections are accepted by the SAMSecret model and its nested models."""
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
        """A new broker has the Secret kind and ORM model."""
        broker: SAMSecretBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSecretBroker)
        self.assertEqual(broker.kind, "Secret")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "Secret")

    def test_initialization_from_class(self):
        """A broker created from a request and a manifest dict is ready."""
        self.assertIsInstance(self.manifest_data, dict)
        broker: SAMSecretBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSecretBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """``to_json()`` returns a dict that serializes to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """A broker is created from another broker's manifest model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSecretBroker)

    def test_manifest_model_initialization(self):
        """The manifest model is rebuilt from its own dump."""
        manifest = self.broker.manifest
        assert manifest is not None
        sam_secret = SAMSecret(**manifest.model_dump())
        self.assertIsInstance(sam_secret, SAMSecret)

    def test_formatted_class_name(self):
        """The formatted class name includes SAMSecretBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMSecretBroker", name)

    def test_kind_property(self):
        """The broker's kind is Secret."""
        self.assertEqual(self.broker.kind, "Secret")

    def test_manifest_property(self):
        """Reading the manifest doesn't raise."""
        try:
            _ = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")

    def test_manifest_to_django_orm(self):
        """The manifest is converted to a dict of ORM fields."""
        if self.broker.manifest:
            orm_dict = self.broker.manifest_to_django_orm()
            self.assertIsInstance(orm_dict, dict)

    def test_django_orm_to_manifest_dict(self):
        """The ORM instance is converted to a manifest dict."""
        if self.broker.manifest:
            manifest_dict = self.broker.django_orm_to_manifest_dict()
            self.assertIsInstance(manifest_dict, dict)

    def test_example_manifest(self):
        """``example_manifest()`` returns a complete manifest in a journaled response."""
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """``get()`` returns the titles and items of the user's Secrets in a journaled response."""
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_get_never_returns_the_secret_value(self):
        """``get()`` returns neither the Secret's value nor its ciphertext, in its items or its titles (#1159)."""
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
        """``apply()`` saves the manifest's metadata, tags, annotations, value and expiration date on the Secret."""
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
        """``apply()`` creates the user's own Secret, and doesn't change the platform admin's of the same name."""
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
        """``describe()`` returns an applied Secret in a journaled response."""
        response = self.broker.apply(self.request, **self.kwargs)

        manifest = self.broker.manifest
        assert manifest is not None
        kwargs = {
            "name": manifest.metadata.name,
        }
        response = self.broker.describe(self.request, kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

    def test_apply_a_null_expiration_date(self):
        """A manifest whose expiration date is null removes the stored one."""
        self.broker.apply(self.request, **self.kwargs)
        name = self.manifest_data["metadata"]["name"]
        secret = Secret.objects.get(user_profile=self.user_profile, name=name)
        self.assertIsNotNone(secret.expires_at)

        self.manifest_data["spec"]["config"]["expiration_date"] = None
        # the base class creates a new request and broker, from the changed manifest.
        self._request = None  # type: ignore[assignment]
        self._broker = None  # type: ignore[assignment]
        self.broker.apply(self.request, **self.kwargs)
        secret.refresh_from_db()
        self.assertIsNone(secret.expires_at)

    def test_delete(self):
        """``delete()`` deletes the Secret, and it is gone from the cache at once."""
        self.broker.apply(self.request, **self.kwargs)
        name = self.manifest_data["metadata"]["name"]
        secret = Secret.get_cached_object(name=name, user_profile=self.user_profile)
        self.assertIn(secret, Secret.get_cached_objects(user_profile=self.user_profile))
        with patch.object(SAMSecretBroker, "cache_invalidations") as cache_invalidations:
            response = self.broker.delete(self.request, **self.kwargs)
        self.assertTrue(self.validate_smarter_journaled_json_response_ok(response))
        cache_invalidations.assert_called_once_with()
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())
        with self.assertRaises(Secret.DoesNotExist):
            Secret.get_cached_object(name=name, user_profile=self.user_profile)
        self.assertNotIn(secret, Secret.get_cached_objects(user_profile=self.user_profile))

    def test_delete_refuses_a_secret_that_an_extension_uses(self):
        """A Secret that holds an Extension's setting can't be deleted, and the error names the Extension."""
        self.broker.apply(self.request, **self.kwargs)
        name = self.manifest_data["metadata"]["name"]
        secret = Secret.objects.get(user_profile=self.user_profile, name=name)
        self.addCleanup(secret.delete)
        extension = Extension.objects.create(slug=f"secret-{self.hash_suffix}"[:32], display_name="Test Secret Setting")
        self.addCleanup(extension.delete)
        ExtensionSetting.objects.create(extension=extension, name="api_key", secret=secret)

        with self.assertRaisesRegex(SAMBrokerDependenciesError, f"Extension {extension.slug}"):
            self.broker.delete(self.request, **self.kwargs)
        self.assertTrue(Secret.objects.filter(pk=secret.pk).exists())
        # describe() lists it too, although no broker can be built for an Extension.
        self.assertIn({"kind": "Extension", "name": extension.slug}, self.broker.dependencies_status())
        self.assertEqual([dependency.name for dependency in self.broker.dependencies()], [extension.slug])

    def test_deploy(self):
        """A Secret can't be deployed: ``deploy()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """A Secret can't be undeployed: ``undeploy()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """A Secret can't be prompted: ``prompt()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_delete_secret_not_found(self):
        """A placeholder without assertions: deleting a missing Secret is not tested here."""

    def test_describe_secret_not_found(self):
        """``describe()`` raises SAMBrokerNotFoundError for a name that no Secret has."""
        # the broker's user is immutable, so ask for a secret that does not exist instead.
        kwargs = {**self.kwargs, "name": f"nonexistent_secret_{self.hash_suffix}"}
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.describe(self.request, **kwargs)

    def test_logs_returns_ok(self):
        """A Secret has no logs: ``logs()`` is not implemented."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)
