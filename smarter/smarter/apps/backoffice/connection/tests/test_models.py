"""Test :mod:`smarter.apps.backoffice.connection.models.connection_base`, :mod:`smarter.apps.backoffice.connection.models.utils`, and the parts of :mod:`smarter.apps.backoffice.connection.models.sql_connection` that need no database server."""

from django.urls import reverse

from smarter.apps.backoffice.connection.models import ConnectionBase, SqlConnection
from smarter.apps.backoffice.connection.models.utils import (
    get_cached_connection_detail_view_and_kind,
)
from smarter.apps.backoffice.connection.urls import ConnectionReverseNames
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError

from .mixins import ApiConnectionTestMixin, SqlConnectionTestMixin


def detail_url(connection, reverse_name: str) -> str:
    return reverse(f"{ConnectionReverseNames.namespace}:{reverse_name}", kwargs={"hashed_id": connection.hashed_id})


class TestApiConnectionModels(ApiConnectionTestMixin):
    """Test ConnectionBase and the connection model utils with an ApiConnection."""

    def test_connection_base_manifest_url(self):
        """Test that ConnectionBase.manifest_url is the detail page of the connection's kind."""
        connection = ConnectionBase.objects.get(pk=self.connection_django_model.pk)  # type: ignore[union-attr]
        self.assertEqual(connection.manifest_url, detail_url(connection, ConnectionReverseNames.api_detailview))

    def test_manifest_url(self):
        """Test that ApiConnection.manifest_url is its detail page."""
        connection = self.connection_django_model
        self.assertEqual(connection.manifest_url, detail_url(connection, ConnectionReverseNames.api_detailview))  # type: ignore[union-attr]

    def test_manifest_url_unsupported_kind(self):
        # a bare ConnectionBase, which no kind subclasses, to test the url of an unsupported kind.
        connection = ConnectionBase(id=1, name="test_unsupported_kind", kind="Plugin")  # type: ignore[abstract]
        with self.assertRaises(SmarterConfigurationError):
            connection.manifest_url  # pylint: disable=W0104

    def test_get_cached_connections_for_user(self):
        self.assertEqual(ConnectionBase.get_cached_connections_for_user(None), [])  # type: ignore[arg-type]
        connections = ConnectionBase.get_cached_connections_for_user(self.admin_user, invalidate=True)
        self.assertIn(self.connection_django_model.pk, [c.pk for c in connections])  # type: ignore[union-attr]
        self.assertEqual(ConnectionBase.get_cached_connections_for_user(self.admin_user), connections)

    def test_get_cached_connection_detail_view_and_kind(self):
        name = self.connection_django_model.name  # type: ignore[union-attr]
        for invalidate in (True, False):
            connection = get_cached_connection_detail_view_and_kind(
                self.admin_user, SAMKinds.API_CONNECTION, name, invalidate=invalidate
            )
            self.assertEqual(connection.pk, self.connection_django_model.pk)  # type: ignore[union-attr]
        self.assertIsNone(
            get_cached_connection_detail_view_and_kind(self.admin_user, SAMKinds.API_CONNECTION, "no_such_connection")
        )
        self.assertIsNone(
            get_cached_connection_detail_view_and_kind(
                self.admin_user, SAMKinds.SQL_CONNECTION, "no_such_connection", invalidate=True
            )
        )
        for kind in (None, SAMKinds.STATIC_PLUGIN):
            with self.subTest(kind=kind), self.assertRaises(SmarterValueError):
                get_cached_connection_detail_view_and_kind(self.admin_user, kind, name)  # type: ignore[arg-type]


class TestSqlConnectionModels(SqlConnectionTestMixin):
    """Test ConnectionBase, the connection model utils and SqlConnection with an SqlConnection."""

    def test_connection_base_manifest_url(self):
        connection = ConnectionBase.objects.get(pk=self.connection_django_model.pk)  # type: ignore[union-attr]
        self.assertEqual(connection.manifest_url, detail_url(connection, ConnectionReverseNames.sql_detailview))

    def test_manifest_url(self):
        """Test that SqlConnection.manifest_url is its detail page."""
        connection = self.connection_django_model
        self.assertEqual(connection.manifest_url, detail_url(connection, ConnectionReverseNames.sql_detailview))  # type: ignore[union-attr]

    def test_get_cached_connection_detail_view_and_kind(self):
        name = self.connection_django_model.name  # type: ignore[union-attr]
        connection = get_cached_connection_detail_view_and_kind(self.admin_user, SAMKinds.SQL_CONNECTION, name)
        self.assertIsInstance(connection, SqlConnection)
        self.assertEqual(connection.pk, self.connection_django_model.pk)  # type: ignore[union-attr]
