"""Test the guard and failure branches of SAMApiConnectionBroker, with its connection, manifest or user replaced."""

import os
from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

from smarter.apps.backoffice.connection.manifest.brokers import SAMConnectionBrokerError
from smarter.apps.backoffice.connection.manifest.brokers.api_connection import (
    SAMApiConnectionBroker,
)
from smarter.apps.backoffice.connection.manifest.brokers.connection_base import (
    SAMConnectionBaseBroker,
)
from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
)

from .base_classes.connection_base import TestSmarterConnectionBrokerBase


class TestApiConnectionBrokerBranches(TestSmarterConnectionBrokerBase):
    """Test SAMApiConnectionBroker when its connection, manifest or user is missing or fails."""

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

    def patch_property(self, name: str, value) -> PropertyMock:
        patcher = patch.object(SAMApiConnectionBroker, name, new_callable=PropertyMock, return_value=value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def test_manifest_from_a_connection_needs_metadata(self):
        broker = self.broker
        broker._manifest = None
        self.patch_property("manifest_data", None)
        self.patch_property("connection", MagicMock())
        with patch.object(SAMApiConnectionBroker, "sam_connection_metadata", return_value=None):
            with self.assertRaises(SAMBrokerNotReadyError):
                _ = broker.manifest

    def test_manifest_to_django_orm_guards(self):
        """A connection spec that isn't a dict, or a missing user profile, raises."""
        broker = self.broker
        manifest = MagicMock()
        self.patch_property("manifest", manifest)
        with patch.object(SAMConnectionBaseBroker, "manifest_to_django_orm", return_value={}):
            manifest.spec.connection.model_dump.return_value = "not a dict"
            with self.assertRaises(SAMConnectionBrokerError):
                broker.manifest_to_django_orm()
            manifest.spec.connection.model_dump.return_value = {"baseUrl": "https://example.com"}
            with patch.object(SAMApiConnectionBroker, "user_profile", new_callable=PropertyMock, return_value=None):
                with self.assertRaises(SAMConnectionBrokerError):
                    broker.manifest_to_django_orm()

    def test_apply_guards(self):
        """Apply refuses a broker without a user, and isn't ready without a connection."""
        broker = self.broker
        with patch.object(SAMApiConnectionBroker, "user", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMConnectionBrokerError):
                broker.apply(self.request)
        with (
            patch.object(SAMApiConnectionBroker, "user", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(SAMApiConnectionBroker, "connection", new_callable=PropertyMock, return_value=None),
        ):
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.apply(self.request)

    def connection_name(self) -> str:
        """Return the name of this test's ApiConnection, and delete every row of that name after the test."""
        name = self.broker.to_snake_case(self.manifest_data["metadata"]["name"])
        ApiConnection.objects.filter(name=name).delete()
        self.addCleanup(ApiConnection.objects.filter(name=name).delete)
        return name

    def new_broker(self) -> SAMApiConnectionBroker:
        """Return a broker of its own, which hasn't looked up its connection yet."""
        return SAMApiConnectionBroker(request=self.request, manifest=self.manifest_data)

    def as_non_admin(self):
        """Return a context in which every broker acts for the user who doesn't administer the account."""
        return patch.multiple(
            SAMApiConnectionBroker,
            user=PropertyMock(return_value=self.non_admin_user),
            user_profile=PropertyMock(return_value=self.non_admin_user_profile),
        )

    def test_a_user_who_is_not_an_admin_may_apply_and_delete_their_own_connection(self):
        """A user who doesn't administer the account applies, then deletes, their own ApiConnection."""
        name = self.connection_name()
        with self.as_non_admin():
            response = self.new_broker().apply(self.request)
            self.assertEqual(response.status_code, HTTPStatus.OK)
            connection = ApiConnection.objects.get(name=name)
            self.assertEqual(connection.user_profile, self.non_admin_user_profile)

            response = self.new_broker().delete(self.request)
            self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(ApiConnection.objects.filter(name=name).exists())

    def test_a_user_who_is_not_an_admin_cannot_change_another_users_connection(self):
        """A user who doesn't administer the account can't apply or delete a connection that someone else owns."""
        name = self.connection_name()
        response = self.new_broker().apply(self.request)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        ApiConnection.objects.filter(name=name).update(sharing="shared")
        with self.as_non_admin():
            for command in ("apply", "delete"):
                with self.subTest(command=command), self.assertRaises(SAMBrokerPermissionError):
                    getattr(self.new_broker(), command)(self.request)
        connection = ApiConnection.objects.get(name=name)
        self.assertEqual(connection.user_profile, self.user_profile)

    def test_an_admin_may_change_another_users_connection(self):
        """An account's administrator may apply a connection that another user in the account owns."""
        name = self.connection_name()
        with self.as_non_admin():
            response = self.new_broker().apply(self.request)
            self.assertEqual(response.status_code, HTTPStatus.OK)
        original = ApiConnection.objects.get(name=name)
        self.assertEqual(original.user_profile, self.non_admin_user_profile)

        response = self.new_broker().apply(self.request)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        connections = ApiConnection.objects.filter(name=name)
        self.assertEqual([connection.pk for connection in connections], [original.pk])

    def test_describe_guards(self):
        broker = self.broker
        with patch.object(SAMApiConnectionBroker, "manifest", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
        manifest = MagicMock()
        manifest.model_dump.side_effect = RuntimeError("bad manifest")
        with patch.object(SAMApiConnectionBroker, "manifest", new_callable=PropertyMock, return_value=manifest):
            with self.assertRaises(SAMConnectionBrokerError):
                broker.describe(self.request)

    def test_no_dependencies_without_a_connection(self):
        self.patch_property("connection", None)
        self.assertEqual(self.broker.dependencies(), [])

    def test_delete_guards(self):
        """Delete refuses a broker without a user, and reports a failing delete."""
        broker = self.broker
        with patch.object(SAMApiConnectionBroker, "user", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMConnectionBrokerError):
                broker.delete(self.request)
        connection = MagicMock()
        connection.delete.side_effect = RuntimeError("database down")
        with (
            patch.object(SAMApiConnectionBroker, "user", new_callable=PropertyMock, return_value=MagicMock()),
            patch.object(SAMApiConnectionBroker, "connection", new_callable=PropertyMock, return_value=connection),
            patch.object(SAMApiConnectionBroker, "verify_ownership"),
            patch.object(SAMApiConnectionBroker, "verify_no_dependencies"),
        ):
            with self.assertRaises(SAMConnectionBrokerError):
                broker.delete(self.request)
