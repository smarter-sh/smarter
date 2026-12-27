"""Test SAMSecretBroker's permission checks, not-found branches and failure handling."""

import os
from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.apps.core.secret.manifest.brokers.secret import (
    SAMSecretBroker,
    SAMSecretBrokerError,
)
from smarter.apps.core.secret.manifest.transformers.secret import SecretTransformer
from smarter.apps.core.secret.models import Secret
from smarter.lib.manifest.broker import SAMBrokerNotFoundError, SAMBrokerNotReadyError


class TestSmarterSecretBrokerBranches(TestSAMBrokerBaseClass):
    """
    Test SAMSecretBroker's permissions, its isolation of the platform's Secrets, and its error handling.

    Any user may apply and delete Secrets of their own, but the broker never finds, lists or returns a Secret of the
    platform account. To reach the error branches, :meth:`admin_broker` replaces the broker's user, Secret and
    transformer; :meth:`fake_transformer` provides a mock SecretTransformer that is not ready, or whose ``create()`` or
    ``save()`` fails.
    """

    def setUp(self):
        super().setUp()
        self._broker_class = SAMSecretBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("secret.yaml")

    @property
    def SAMBrokerClass(self) -> type[SAMSecretBroker]:
        return SAMSecretBroker

    @property
    def broker(self) -> SAMSecretBroker:
        return super().broker  # type: ignore[return-value]

    def patch_property(self, name: str, value) -> PropertyMock:
        patcher = patch.object(SAMSecretBroker, name, new_callable=PropertyMock, return_value=value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def patch_base_name(self, value) -> PropertyMock:
        """Patch ``AbstractBroker.name``, which ``SAMSecretBroker.name`` calls first."""
        patcher = patch.object(AbstractBroker, "name", new_callable=PropertyMock, return_value=value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def fake_transformer(self, ready: bool = True, create_error=None, save_error=None) -> MagicMock:
        transformer = MagicMock(spec=SecretTransformer)
        transformer.ready = ready
        transformer.create.side_effect = create_error
        transformer.save.side_effect = save_error
        return transformer

    def admin_broker(self, transformer=None, secret=None, user=None) -> SAMSecretBroker:
        broker = self.broker
        if user is None:
            user = self.admin_user
        self.patch_property("user", user)
        self.patch_property("secret_transformer", transformer)
        self.patch_property("secret", secret)
        for name in ("verify_no_dependencies", "cache_invalidations", "to_json"):
            patcher = patch.object(broker, name, return_value={})
            patcher.start()
            self.addCleanup(patcher.stop)
        return broker

    def test_apply_and_delete_require_a_user(self):
        """Apply and delete refuse a broker without a user."""
        broker = self.broker
        with patch.object(SAMSecretBroker, "user", new_callable=PropertyMock, return_value=None):
            for command in ("apply", "delete"):
                with self.subTest(command=command), self.assertRaises(SAMSecretBrokerError):
                    getattr(broker, command)(self.request)

    def test_a_user_who_is_not_an_admin_may_apply(self):
        """A user who doesn't administer the account may apply a Secret."""
        secret = MagicMock(spec=Secret)
        broker = self.admin_broker(transformer=self.fake_transformer(), secret=secret, user=self.non_admin_user)
        self.assertEqual(broker.apply(self.request).status_code, HTTPStatus.OK)
        secret.refresh_from_db.assert_called_once()

    def test_a_user_who_is_not_an_admin_applies_their_own_secret(self):
        """A regular user's apply creates their own Secret and leaves an admin's Secret of that name alone."""
        name = self.manifest_data["metadata"]["name"]
        Secret.objects.filter(user_profile=self.user_profile, name=name).delete()
        admin_secret = Secret.objects.create(
            name=name,
            user_profile=self.user_profile,
            encrypted_value=Secret.encrypt(f"admin-value-{self.hash_suffix}"),
        )
        self.addCleanup(Secret.objects.filter(pk=admin_secret.pk).delete)
        self.addCleanup(Secret.objects.filter(user_profile=self.non_admin_user_profile, name=name).delete)
        broker = self.broker
        self.patch_property("user", self.non_admin_user)
        self.patch_property("user_profile", self.non_admin_user_profile)

        response = broker.apply(self.request)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        own_secret = Secret.objects.get(user_profile=self.non_admin_user_profile, name=name)
        self.assertNotEqual(own_secret.pk, admin_secret.pk)
        admin_secret.refresh_from_db()
        self.assertEqual(admin_secret.get_secret(update_last_accessed=False), f"admin-value-{self.hash_suffix}")

    def test_a_user_who_is_not_an_admin_may_delete(self):
        """A user who doesn't administer the account may delete a Secret."""
        secret = MagicMock(spec=Secret)
        broker = self.admin_broker(secret=secret, user=self.non_admin_user)
        self.assertEqual(broker.delete(self.request).status_code, HTTPStatus.OK)
        secret.delete.assert_called_once()

    def test_apply_requires_a_manifest(self):
        """Apply isn't ready without a manifest."""
        broker = self.admin_broker(transformer=self.fake_transformer())
        self.patch_property("manifest", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.apply(self.request)

    def test_apply_requires_a_secret_transformer(self):
        """Apply raises without a SecretTransformer."""
        broker = self.admin_broker(transformer=None)
        with self.assertRaises(SAMSecretBrokerError):
            broker.apply(self.request)

    def test_apply_reports_a_create_failure(self):
        """A failing create() is returned as an error response."""
        broker = self.admin_broker(transformer=self.fake_transformer(create_error=RuntimeError("create failed")))
        self.assertGreaterEqual(broker.apply(self.request).status_code, HTTPStatus.BAD_REQUEST)

    def test_apply_reports_a_save_failure(self):
        """A failing save() is returned as an error response."""
        broker = self.admin_broker(transformer=self.fake_transformer(save_error=RuntimeError("save failed")))
        self.assertGreaterEqual(broker.apply(self.request).status_code, HTTPStatus.BAD_REQUEST)

    def test_apply_reports_a_missing_secret_after_save(self):
        """A save() that leaves no Secret is returned as an error response."""
        broker = self.admin_broker(transformer=self.fake_transformer())
        self.assertGreaterEqual(broker.apply(self.request).status_code, HTTPStatus.BAD_REQUEST)

    def test_apply_saves_and_refreshes_the_secret(self):
        """A ready transformer is saved and the Secret refreshed."""
        secret = MagicMock(spec=Secret)
        broker = self.admin_broker(transformer=self.fake_transformer(), secret=secret)
        self.assertEqual(broker.apply(self.request).status_code, HTTPStatus.OK)
        secret.refresh_from_db.assert_called_once()

    def test_apply_reports_a_transformer_that_isnt_ready(self):
        """A transformer that isn't ready after create() is returned as an error response."""
        broker = self.admin_broker(transformer=self.fake_transformer(ready=False))
        self.assertGreaterEqual(broker.apply(self.request).status_code, HTTPStatus.BAD_REQUEST)

    def test_delete_without_a_secret(self):
        """Delete isn't ready without a Secret."""
        broker = self.admin_broker()
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.delete(self.request)
        self.assertEqual(broker.dependencies(), [])
        self.assertIsNone(broker.django_orm_to_manifest_dict())

    def test_delete_failure(self):
        """A failing delete() is reported as SAMSecretBrokerError."""
        secret = MagicMock(spec=Secret)
        secret.delete.side_effect = RuntimeError("delete failed")
        broker = self.admin_broker(secret=secret)
        with self.assertRaises(SAMSecretBrokerError):
            broker.delete(self.request)

    def test_describe_without_a_user_profile(self):
        """Describe can't find anything without a user profile."""
        broker = self.broker
        self.patch_property("user_profile", None)
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request)

    def test_describe_a_secret_that_does_not_exist(self):
        """Describe raises SAMBrokerNotFoundError for an unknown name."""
        broker = self.broker
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request, name=f"no_such_secret_{self.hash_suffix}")

    def platform_secret(self) -> Secret:
        """Return a new Secret that the platform account owns, which is deleted after the test."""
        secret = Secret.objects.create(
            name=f"test_broker_platform_secret_{self.hash_suffix}",
            user_profile=smarter_cached_objects.smarter_admin_user_profile,
            encrypted_value=Secret.encrypt(f"platform-value-{self.hash_suffix}"),
        )
        self.addCleanup(Secret.objects.filter(pk=secret.pk).delete)
        return secret

    def test_describe_refuses_a_platform_secret(self):
        """Describe doesn't find, nor return the value of, a Secret that the platform account owns."""
        secret = self.platform_secret()
        broker = self.broker
        self.patch_property("user_profile", self.non_admin_user_profile)
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.describe(self.request, name=secret.name)

    def test_get_omits_a_platform_secret(self):
        """Get doesn't list a Secret that the platform account owns."""
        secret = self.platform_secret()
        broker = self.broker
        self.patch_property("user_profile", self.non_admin_user_profile)
        for kwargs in ({"name": secret.name}, {}):
            with self.subTest(kwargs=kwargs):
                response = broker.get(self.request, **kwargs)
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertNotIn(secret.name.encode(), response.content)
                self.assertNotIn(f"platform-value-{self.hash_suffix}".encode(), response.content)

    def test_django_orm_to_manifest_dict_needs_an_account_and_user_profile(self):
        """The ORM-to-manifest conversion needs an account and a user profile."""
        broker = self.broker
        self.patch_property("secret", MagicMock(spec=Secret))
        with patch.object(SAMSecretBroker, "account", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMSecretBrokerError):
                broker.django_orm_to_manifest_dict()
        with patch.object(SAMSecretBroker, "user_profile", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMSecretBrokerError):
                broker.django_orm_to_manifest_dict()

    def test_manifest_checks(self):
        """A manifest of the wrong type is rejected, and the conversion to the ORM needs a SAMSecret."""
        broker = self.broker
        broker._manifest = {"kind": "Secret"}  # type: ignore[assignment]
        with self.assertRaises(SAMSecretBrokerError):
            _ = broker.manifest
        broker._manifest = None
        self.patch_property("manifest", None)
        with self.assertRaises(SAMSecretBrokerError):
            broker.manifest_to_django_orm()

    def test_no_name_is_not_a_warning(self):
        """
        A broker without a name, e.g. for example-manifest or json-schema, logs no warning (issue #965).

        The commands that need a name fail with their own error.
        """
        broker = self.broker
        self.patch_base_name(None)
        self.patch_property("secret_transformer", None)
        broker._name = None  # pylint: disable=protected-access
        with patch("smarter.apps.core.secret.manifest.brokers.secret.logger") as mock_logger:
            self.assertIsNone(broker.name)
            self.assertIsNone(broker.name)
        mock_logger.warning.assert_not_called()
        self.assertEqual(mock_logger.debug.call_count, 2)

    def test_name_from_the_secret(self):
        """Without a name in the manifest, the name is the Secret's, and is returned."""
        broker = self.broker
        self.patch_base_name(None)
        secret = MagicMock(spec=Secret)
        secret.name = "the-secret"
        self.patch_property("secret_transformer", self.fake_transformer())
        self.patch_property("secret", secret)
        self.assertEqual(broker.name, "the-secret")

    def test_secret_without_a_transformer(self):
        """There's no Secret without a SecretTransformer."""
        broker = self.broker
        self.patch_property("secret_transformer", None)
        self.assertIsNone(broker.secret)
        broker.init_secret()
        self.assertIsNone(broker._manifest)
