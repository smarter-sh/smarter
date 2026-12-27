# pylint: disable=wrong-import-position
"""Test SecretTransformer, which converts between a Secret's manifest and its database row, with manifest files."""

import os

import yaml

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.manifest.models.secret.const import MANIFEST_KIND
from smarter.apps.core.secret.manifest.models.secret.model import SAMSecret
from smarter.apps.core.secret.manifest.transformers.secret import (
    SecretTransformer,
    SmarterSecretTransformerError,
)
from smarter.apps.core.secret.models import Secret
from smarter.common.utils import to_snake_case
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import required

HERE = os.path.abspath(os.path.dirname(__file__))
DATA = os.path.join(HERE, "..", "..", "models", "tests", "data")


class TestSmarterSecretTransformer(TestAccountMixin):
    """
    Test the life cycle of a Secret through SecretTransformer: load, create, update, look up and delete.

    A transformer can be initialized from a manifest, a name, an id, a Secret or a manifest dict, and finds only the
    Secrets of its own user profile. The manifests are files of the test data folder, and the Secrets are real rows. The
    numbers in the test names reflect the order in which the operations build on each other.
    """

    def get_data_full_filepath(self, filename: str) -> str:
        return os.path.join(DATA, filename)

    def test_manager_01_empty(self):
        """A transformer needs a manifest, a name, an id, a Secret or a manifest dict."""
        with self.assertRaises(SmarterSecretTransformerError):
            SecretTransformer(user_profile=self.user_profile)

    def test_manager_02_example_manifest(self):
        """``example_manifest()`` returns a dict, without an instance."""
        example_manifest = SecretTransformer.example_manifest()
        self.assertIsInstance(example_manifest, dict)

    def test_manager_03_manifest_load(self):
        """A transformer loaded from a manifest has its values, an encrypted copy of the value, and no Secret yet."""
        filespec = self.get_data_full_filepath("secret-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)

        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertEqual(secret_transformer.name, manifest.metadata.name)
        self.assertEqual(secret_transformer.api_version, manifest.apiVersion)
        self.assertEqual(secret_transformer.kind, MANIFEST_KIND)
        self.assertEqual(secret_transformer.kind, manifest.kind)

        django_model_dict = secret_transformer.manifest_to_django_orm()
        self.assertEqual(secret_transformer.value, "test-password", "Value should match the manifest value")
        self.assertNotEqual(
            secret_transformer.encrypted_value,
            secret_transformer.value,
            "Encrypted value should not be equal to the plain value",
        )
        self.assertEqual(secret_transformer.description, "A secret for testing purposes")
        self.assertIsNone(secret_transformer.last_accessed, "Last accessed should be None")
        self.assertEqual(required(secret_transformer.expires_at, "expires_at").date().isoformat(), "2026-12-31")
        self.assertIsNone(secret_transformer.id, "ID should be None")
        self.assertIsNone(secret_transformer.secret, "Secret should not be set yet")
        self.assertIsNone(secret_transformer.secret_serializer, "Secret serializer should not be set yet")
        self.assertIsInstance(django_model_dict, dict, "django_model_dict should be a dictionary")
        self.assertIsInstance(self.user_profile, UserProfile)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.data, dict, "Secret manager data should be a dictionary")
        self.assertIsInstance(secret_transformer.yaml, str, "Secret manager yaml should exist and be a string")
        try:
            if not isinstance(secret_transformer.yaml, str):
                raise ValueError("YAML should be a string")
            yaml.safe_load(secret_transformer.yaml)
        except yaml.YAMLError as exc:
            self.fail(f"secret_transformer.yaml generated invalid YAML:\n{yaml}\n{exc}")

        self.assertIsInstance(
            secret_transformer.yaml_to_json(secret_transformer.yaml),
            dict,
            "YAML to JSON conversion should return a dictionary",
        )
        self.assertTrue(secret_transformer.is_valid_yaml(secret_transformer.yaml), "YAML should be valid")
        self.assertIsInstance(secret_transformer.to_json(), dict, "to_json should return a dictionary")

    def test_manager_04_create_instance(self):
        """``create()`` saves a Secret with the manifest's name, description, value and expiration date."""
        filespec = self.get_data_full_filepath("secret-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)

        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)

        self.assertTrue(secret_transformer.create())
        self.assertIsNotNone(secret_transformer.secret, "Secret should be set after creation")
        secret = secret_transformer.secret
        assert secret is not None
        secret_manifest = secret_transformer.manifest
        assert secret_manifest is not None
        self.assertIsNotNone(
            required(secret_transformer.secret_serializer, "secret_serializer").data,
            "Secret serializer should be set after creation",
        )
        self.assertEqual(secret_transformer.user_profile, secret.user_profile)

        self.assertEqual(secret.name, secret_transformer.name, "Secret name should match the manifest name")
        self.assertEqual(
            secret.name,
            secret_manifest.metadata.name,
            "Secret name should match the manifest metadata name",
        )
        self.assertEqual(
            secret.get_secret(update_last_accessed=False),
            secret_transformer.value,
            f"Secret value should be {secret_transformer.value}",
        )
        self.assertEqual(
            secret.description,
            secret_transformer.description,
            "Secret description should match the manifest description",
        )
        self.assertEqual(
            secret.description,
            secret_manifest.metadata.description,
            "Secret description should match the manifest metadata description",
        )
        self.assertEqual(
            required(secret.expires_at, "secret.expires_at").date(),
            required(secret_transformer.expires_at, "expires_at").date(),
            "Secret expires_at should match the manifest expires_at",
        )
        self.assertEqual(
            required(secret.expires_at, "secret.expires_at").date(),
            required(secret_manifest.spec.config.expiration_date, "expiration_date").date(),
            "Secret expires_at should match the manifest spec config expiration_date",
        )

    def test_manager_05_initialize(self):
        """A manifest whose Secret already exists loads that Secret."""
        filespec = self.get_data_full_filepath("secret-good.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)

        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)

    def test_manager_06_update(self):
        """``update()`` saves the new values of the manifest on the Secret."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)

        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertTrue(secret_transformer.update())

        self.assertIsNotNone(secret_transformer.secret, "Secret should be set after update")
        secret = secret_transformer.secret
        assert secret is not None
        secret_manifest = secret_transformer.manifest
        assert secret_manifest is not None
        self.assertIsNotNone(
            required(secret_transformer.secret_serializer, "secret_serializer").data,
            "Secret serializer should be set after update",
        )
        self.assertEqual(secret.name, secret_transformer.name, "Secret name should match the manifest name")
        self.assertEqual(
            secret.name,
            secret_manifest.metadata.name,
            "Secret name should match the manifest metadata name",
        )
        self.assertEqual(
            secret.get_secret(update_last_accessed=False),
            secret_transformer.value,
            "Secret value should match the manifest value",
        )
        self.assertEqual(
            secret.get_secret(update_last_accessed=False),
            secret_transformer.value,
            "Secret value should match the manifest value",
        )
        self.assertEqual(
            secret.description,
            secret_transformer.description,
            "Secret description should match the manifest description",
        )
        self.assertEqual(
            secret.description,
            secret_manifest.metadata.description,
            "Secret description should match the manifest metadata description",
        )
        self.assertEqual(
            required(secret.expires_at, "secret.expires_at").date(),
            required(secret_transformer.expires_at, "expires_at").date(),
            "Secret expires_at should match the manifest expires_at",
        )
        self.assertEqual(
            required(secret.expires_at, "secret.expires_at").date(),
            required(secret_manifest.spec.config.expiration_date, "expiration_date").date(),
            "Secret expires_at should match the manifest spec config expiration_date",
        )

    def test_manager_07_update_last_accessed(self):
        """Reading the value records when it was read, unless ``update_last_accessed`` is False."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret = secret_transformer.secret
        assert secret is not None

        # basic test of last_accessed
        last_updated_before = secret.last_accessed
        value = secret.get_secret()
        self.assertIsNotNone(value, "Secret value should not be None")
        self.assertEqual(value, "a-different-test-password")
        last_updated_after = secret.last_accessed
        self.assertNotEqual(last_updated_before, last_updated_after, "Last accessed time should be updated")

        # test with disabled update_last_accessed
        last_updated_before = secret.last_accessed
        secret.get_secret(update_last_accessed=False)
        last_updated_after = secret.last_accessed
        self.assertEqual(last_updated_before, last_updated_after, "Last accessed time should not be updated")

    def test_manager_08_initialize_by_name(self):
        """A transformer initialized with a name finds the user's Secret of that name."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        secret_transformer = SecretTransformer(name=manifest.metadata.name, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertEqual(secret_transformer.name, to_snake_case(manifest.metadata.name))
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret_transformer.delete()

    def test_manager_09_initialize_by_id(self):
        """A transformer initialized with an id finds the Secret."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        secret_transformer = SecretTransformer(name=manifest.metadata.name, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret_id = required(secret_transformer.secret, "secret").id

        secret_transformer = SecretTransformer(secret_id=secret_id, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertEqual(required(secret_transformer.secret, "secret").id, secret_id)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret_transformer.delete()

    def test_manager_10_initialize_by_secret_instance(self):
        """A transformer is initialized with a Secret instance."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        secret_transformer = SecretTransformer(name=manifest.metadata.name, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        secret = secret_transformer.secret
        self.assertIsInstance(secret, Secret)

        secret_transformer = SecretTransformer(secret=secret, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertEqual(required(secret_transformer.secret, "secret").id, required(secret, "secret").id)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret_transformer.delete()

    def test_manager_11_initialize_by_secret_serializer(self):
        """A transformer initialized with the JSON of an existing Secret updates that Secret."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        secret_transformer = SecretTransformer(name=manifest.metadata.name, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        secret_dict = secret_transformer.to_json()
        self.assertIsInstance(secret_dict, dict, msg="Secret serializer data should be a dictionary:")
        secret_transformer = SecretTransformer(data=secret_dict, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertIsInstance(secret_transformer.secret, Secret)
        self.assertEqual(required(secret_transformer.secret, "secret").id, secret_transformer.id)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        secret_transformer.delete()

    def test_manager_12_initialize_by_different_user_profile(self):
        """A transformer doesn't find another user's Secret, not even one of the same account."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        # a SecretTransformer finds only the user profile's own Secret of that name, so another
        # user of the account does not find this one.
        other = SecretTransformer(name=manifest.metadata.name, user_profile=self.non_admin_user_profile)
        self.assertIsNone(other.secret)
        self.assertFalse(other.ready)

        secret_transformer.delete()

    def test_manager_13_delete(self):
        """``delete()`` deletes the Secret, after which the transformer is not ready."""
        filespec = self.get_data_full_filepath("secret-good-update.yaml")
        manifest_data = read_manifest_file(filespec)
        self.assertTrue(manifest_data, msg="the manifest is empty")
        manifest = SAMSecret(**manifest_data)
        secret_transformer = SecretTransformer(manifest=manifest, user_profile=self.user_profile)
        secret_transformer.create()

        secret_transformer = SecretTransformer(name=manifest.metadata.name, user_profile=self.user_profile)
        self.assertIsInstance(secret_transformer, SecretTransformer)
        self.assertTrue(secret_transformer.ready, "Secret manager should be ready")
        self.assertIsInstance(secret_transformer.secret, Secret)
        self.assertTrue(secret_transformer.delete())

        self.assertIsNone(secret_transformer.secret, "Secret should be None after deletion")
        self.assertIsNone(secret_transformer.secret_serializer, "Secret serializer should be None after deletion")
        self.assertFalse(secret_transformer.ready, "Secret manager should not be ready after deletion")
        secret_transformer.delete()
