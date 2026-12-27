# pylint: disable=W0613
"""
The web console's api for the Connection list: the list itself, and its clone, rename and delete actions.

The list shows ApiConnections and SqlConnections together, since both have a row in the table of
:class:`~smarter.apps.backoffice.connection.models.ConnectionBase`. Renaming and deleting need only that row. Cloning
needs the connection's settings as well, so :class:`ConnectionListApiCloneView` clones the ApiConnection or the
SqlConnection itself.

The behavior that all of the console's lists share is in :mod:`smarter.apps.core.account.api.web.listview`. The urls are
in :mod:`smarter.apps.backoffice.connection.api.web.urls`.
"""

from django.db import models, transaction

from smarter.apps.backoffice.connection.caching import (
    invalidate_all_cached_connections_for_user_profile,
)
from smarter.apps.backoffice.connection.models import (
    ApiConnection,
    ConnectionBase,
    SqlConnection,
)
from smarter.apps.backoffice.connection.serializers import (
    ApiConnectionSerializer,
    ConnectionSerializer,
    SqlConnectionSerializer,
)
from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING])


class ConnectionListApiView(SmarterListApiView):
    """
    Return the connections that the signed-in user may read, as JSON, for the Connection list page.

    The url may restrict the list to the user's own connections, ``owned``, or to those of other people, ``shared``. The
    list is cached until a connection, or a plugin that uses one, changes: see
    :mod:`smarter.apps.backoffice.connection.receivers`.
    """

    model = ConnectionBase
    serializer_class = ConnectionSerializer
    listview_cache_kind = "Connection"
    listview_label = "Connections"


CONCRETE_CONNECTIONS = {
    SAMKinds.SQL_CONNECTION.value: (SqlConnection, SqlConnectionSerializer),
    SAMKinds.API_CONNECTION.value: (ApiConnection, ApiConnectionSerializer),
}
"""The concrete model and serializer of each kind of connection."""


class ConnectionListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete actions of the Connection list have in common.

    It sets the model, the serializer, the name of the url's parameter and the label in messages, and discards the
    user's cached connections after each action. It precedes the action's own class among the bases:

    .. code-block:: python

        class ConnectionListApiDeleteView(ConnectionListApiActionMixin, SmarterListApiDeleteView):
            ...
    """

    model = ConnectionBase
    serializer_class = ConnectionSerializer
    id_kwarg = "connection_id"
    kind_label = "Connection"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """
        Discard the cached lists of the user's connections, after an action has changed one of them.

        :param user_profile: The user's UserProfile.
        """
        invalidate_all_cached_connections_for_user_profile(user_profile=user_profile)


class ConnectionListApiCloneView(ConnectionListApiActionMixin, SmarterListApiCloneView):
    """Clone a connection that the user may read.

    The clone belongs to the user.
    """

    def clone_row(self, user_profile: "UserProfile", row: models.Model, new_name: str) -> models.Model:
        """
        Clone the concrete connection, so that the clone has its subclass row.

        :param user_profile: The clone's owner.
        :param row: The connection.
        :param new_name: The clone's name.
        :returns: The clone, an ApiConnection or a SqlConnection.
        :raises ValueError: If the connection's kind is neither.
        """
        kind = getattr(row, "kind")
        if kind not in CONCRETE_CONNECTIONS:
            raise ValueError(f"Unsupported connection kind: {kind}")
        model, _ = CONCRETE_CONNECTIONS[kind]
        with transaction.atomic():
            connection = model.objects.get(id=row.pk)
            clone = connection.clone(new_name=new_name, user_profile=user_profile)  # type: ignore[arg-type]
        return clone

    def serialize(self, row: models.Model) -> SmarterDictType:
        """
        Serialize the clone with the serializer of its kind.

        :param row: The clone, an ApiConnection or a SqlConnection.
        :returns: The serialized settings.
        """
        _, serializer_class = CONCRETE_CONNECTIONS[getattr(row, "kind")]
        data = dict(serializer_class(row, context={"request": self.request}).data)
        return data


class ConnectionListApiDeleteView(ConnectionListApiActionMixin, SmarterListApiDeleteView):
    """Delete a connection that the user may manage."""


class ConnectionListApiRenameView(ConnectionListApiActionMixin, SmarterListApiRenameView):
    """Rename a connection that the user may manage."""
