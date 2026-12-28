"""
The Django REST Framework serializers of connections.

- :class:`ConnectionSerializer` serializes the fields that every connection has, for the web console's Connection list.
- :class:`SqlConnectionSerializer` and :class:`ApiConnectionSerializer` serialize all the settings of one kind. The
  brokers use them to answer the cli's ``get`` command, and the list's api to return a clone.

None of them contains a password or an api key. Those fields refer to Smarter Secrets, and hold the Secret's name or id.
"""

import sys

from rest_framework import serializers

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
)
from smarter.apps.core.secret.models import Secret

from .manifest.models.api_connection.const import MANIFEST_KIND as API_CONNECTION_KIND
from .manifest.models.sql_connection.const import MANIFEST_KIND as SQL_CONNECTION_KIND
from .models import (
    ApiConnection,
    ConnectionBase,
    SqlConnection,
)


def is_sphinx_build():
    """
    Return True when the module is being imported by a Sphinx build.

    :returns: True if ``sphinx`` is in ``sys.modules``.
    """
    return "sphinx" in sys.modules


class ConnectionSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize the metadata, owner and kind of a connection, whichever kind it is.

    The web console's Connection list uses it, since the list shows ApiConnections and SqlConnections together. For the
    settings of one kind, use :class:`SqlConnectionSerializer` or :class:`ApiConnectionSerializer`.
    """

    # pylint: disable=missing-class-docstring
    class Meta(MetaDataWithOwnershipModelSerializer.Meta):
        model = ConnectionBase
        fields = [
            "id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "description",
            "version",
            "annotations",
            "sharing",
            "tags",
            "manifest_url",
            "ready",
            "kind",
        ]
        read_only_fields = getattr(MetaDataWithOwnershipModelSerializer.Meta, "read_only_fields", []) + [
            "last_accessed",
            "expires_at",
            "manifest_url",
            "ready",
        ]


class SqlConnectionSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize the settings of a SqlConnection.

    ``password`` and ``proxy_password`` are the ids of Smarter Secrets, never the passwords themselves. The keys are in
    snake_case, and the broker converts them to camelCase for the cli. ``db_engine`` isn't among the fields: the
    manifest, which the cli's ``describe`` command returns, contains it.

    .. code-block:: python

        connection = SqlConnection.objects.with_read_permission_for(user).first()
        SqlConnectionSerializer(connection).data["hostname"]  # "mysql.example.com"
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = SqlConnection
        kind = SQL_CONNECTION_KIND
        fields = [
            "name",
            "description",
            "authentication_method",
            "timeout",
            "use_ssl",
            "ssl_cert",
            "ssl_key",
            "ssl_ca",
            "hostname",
            "port",
            "database",
            "username",
            "password",
            "pool_size",
            "max_overflow",
            "proxy_protocol",
            "proxy_host",
            "proxy_port",
            "proxy_username",
            "proxy_password",
            "ssh_known_hosts",
        ]


class ApiConnectionSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serialize the settings of an ApiConnection.

    ``api_key`` and ``proxy_password`` are the names of Smarter Secrets, never their values, and are read-only. The keys
    are in snake_case, and the broker converts them to camelCase for the cli.

    .. code-block:: python

        connection = ApiConnection.objects.with_read_permission_for(user).first()
        ApiConnectionSerializer(connection).data["base_url"]  # "https://api.example.com"
    """

    user_profile: "serializers.SlugRelatedField[UserProfile]" = serializers.SlugRelatedField(  # type: ignore[assignment]  # DRF lets a subclass replace a declared field with another kind; the base annotates it as UserProfileSerializer
        slug_field="name", read_only=True
    )
    """The name of the owner's UserProfile."""

    api_key: "serializers.SlugRelatedField[Secret]" = serializers.SlugRelatedField(slug_field="name", read_only=True)
    """The name of the Secret that holds the api key, or None."""

    proxy_password: "serializers.SlugRelatedField[Secret]" = serializers.SlugRelatedField(
        slug_field="name", read_only=True
    )
    """The name of the Secret that holds the proxy's password, or None."""

    # pylint: disable=missing-class-docstring
    class Meta:
        model = ApiConnection
        kind = API_CONNECTION_KIND
        fields = [
            "user_profile",
            "name",
            "description",
            "base_url",
            "api_key",
            "auth_method",
            "timeout",
            "proxy_protocol",
            "proxy_host",
            "proxy_port",
            "proxy_username",
            "proxy_password",
        ]
