"""
The model that every connection extends, whichever its kind.

:class:`ConnectionBase` makes it possible to list, rename and delete connections without knowing whether each is an
:class:`~smarter.apps.backoffice.connection.models.ApiConnection` or a
:class:`~smarter.apps.backoffice.connection.models.SqlConnection`.
"""

from abc import abstractmethod

from cache_results import cache_results
from django.db import models
from django.urls import reverse

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    User,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING])


class ConnectionBase(MetaDataWithOwnershipModel):
    """
    The metadata, owner and kind of a connection, which ApiConnection and SqlConnection extend.

    The model isn't abstract. It has a table of its own, and each connection has a row in it as well as in the table of
    its kind (Django's `multi-table inheritance
    <https://docs.djangoproject.com/en/6.0/topics/db/models/#multi-table-inheritance>`_). A query of ``ConnectionBase``
    therefore returns the connections of both kinds, but without their settings: the web console's Connection list needs
    no more than that.

    Create an :class:`~smarter.apps.backoffice.connection.models.SqlConnection` or an
    :class:`~smarter.apps.backoffice.connection.models.ApiConnection`, never a ``ConnectionBase``. A new kind of
    connection extends this class, implements :attr:`connection_string`, and adds its kind to
    :attr:`CONNECTION_KIND_CHOICES` and :attr:`manifest_url`.

    The name, description, version, tags, owner and sharing come from
    :class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel`.
    """

    CONNECTION_KIND_CHOICES = [
        (SAMKinds.SQL_CONNECTION.value, SAMKinds.SQL_CONNECTION.value),
        (SAMKinds.API_CONNECTION.value, SAMKinds.API_CONNECTION.value),
    ]
    """The choices of :attr:`kind`: the SAM kinds ``SqlConnection`` and ``ApiConnection``."""

    kind = models.CharField(
        help_text="The kind of connection. Example: 'SQL', 'API'.",
        max_length=50,
        choices=CONNECTION_KIND_CHOICES,
    )
    """The SAM kind of the connection, which says which table holds its settings."""

    @property
    def is_billable_resource(self) -> bool:
        """
        Return True: the use of a connection can be charged, so its budgets are checked.

        :returns: True.
        """
        return True

    @property
    def formatted_class_name(self) -> str:
        """
        Return the class name and the instance's id, formatted for the log.

        :returns: The formatted class name.
        """

        class_name = f"{__name__}.{ConnectionBase.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def manifest_url(self) -> str:
        """
        Return the url of the connection's manifest page in the web console.

        .. code-block:: python

            sql_connection.manifest_url  # "/connection/connections/sql-connection/<hashed id>/"

        :returns: The url's path.
        :raises SmarterConfigurationError: If the connection's kind is neither SqlConnection nor ApiConnection.
        """
        if self.kind == SAMKinds.SQL_CONNECTION.value:
            # pylint: disable=C0415
            from smarter.apps.backoffice.connection.urls import ConnectionReverseNames

            return reverse(
                f"{ConnectionReverseNames.namespace}:{ConnectionReverseNames.sql_detailview}",
                kwargs={"hashed_id": self.hashed_id},
            )
        elif self.kind == SAMKinds.API_CONNECTION.value:
            # pylint: disable=C0415
            from smarter.apps.backoffice.connection.urls import ConnectionReverseNames

            return reverse(
                f"{ConnectionReverseNames.namespace}:{ConnectionReverseNames.api_detailview}",
                kwargs={"hashed_id": self.hashed_id},
            )
        else:
            logger.error(
                "Unsupported connection kind '%s' for connection '%s'. Cannot construct manifest URL.",
                self.kind,
                self.name,
            )
            raise SmarterConfigurationError(f"Unsupported connection kind '{self.kind}' for connection '{self.name}'.")

    @property
    @abstractmethod
    def connection_string(self) -> str:
        """
        Return a text that identifies the connection, with its credentials masked.

        Each kind implements it.

        :returns: The connection string.
        :raises NotImplementedError: Always, in this class.
        """
        raise NotImplementedError

    @classmethod
    def get_cached_connections_for_user(cls, user: User, invalidate: bool = False) -> list["ConnectionBase"]:
        """
        Return the ApiConnections and SqlConnections that a user may read, from the cache if possible.

        Unlike a query of ``ConnectionBase``, it returns instances of the concrete models, with their settings.

        .. code-block:: python

            ConnectionBase.get_cached_connections_for_user(user)  # [<SqlConnection: ...>, <ApiConnection: ...>]

        :param user: The user.
        :param invalidate: Whether to discard the cached result first.
        :returns: The connections. The list is empty if ``user`` is None.
        """

        if user is None:
            logger.warning("user is None")
            return []

        # pylint: disable=W0613
        @cache_results()
        def _get_connections_for_user(username: str) -> list["ConnectionBase"]:
            """
            Read the connections of every kind that the user may read, without duplicates.

            The result is cached.

            :param username: The user's name, which is the cache key. The query itself uses the enclosing ``user``.
            :returns: The connections.
            """
            instances: list["ConnectionBase"] = []
            for subclass in ConnectionBase.__subclasses__():
                instances.extend(subclass.objects.with_read_permission_for(user))
            unique_instances = {(instance.__class__, instance.pk): instance for instance in instances}.values()
            logger.debug(
                "found and cached %s connections for user id %s",
                len(unique_instances),
                user.pk,
            )
            return list(unique_instances)

        if invalidate:
            _get_connections_for_user.invalidate(user.username)

        return _get_connections_for_user(user.username)


__all__ = [
    "ConnectionBase",
]
