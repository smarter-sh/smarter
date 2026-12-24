# pylint: disable=W0613
"""
This module contains views to implement the React.

ConnectionBase list view in the Smarter Dashboard.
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
    Render the connection list view for the Smarter Workbench web console.

    This view displays all connections available to the authenticated user as cards, providing a quick overview and access to connection details.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    :returns: Rendered HTML page with a card for each connection, or a 404 error page if the user is not authenticated.
    :rtype: HttpResponse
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
    """The connection list's resource, for its clone, rename and delete apis."""

    model = ConnectionBase
    serializer_class = ConnectionSerializer
    id_kwarg = "connection_id"
    kind_label = "Connection"

    def invalidate_caches(self, user_profile: "UserProfile") -> None:
        """Invalidate the user's cached connections."""
        invalidate_all_cached_connections_for_user_profile(user_profile=user_profile)


class ConnectionListApiCloneView(ConnectionListApiActionMixin, SmarterListApiCloneView):
    """Clone a connection that the user may read: its concrete ApiConnection or SqlConnection, with its subclass row."""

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
        Return the clone, with its kind's serializer.

        :param row: The clone.
        :returns: Its serializer's data.
        """
        _, serializer_class = CONCRETE_CONNECTIONS[getattr(row, "kind")]
        data = dict(serializer_class(row, context={"request": self.request}).data)
        return data


class ConnectionListApiDeleteView(ConnectionListApiActionMixin, SmarterListApiDeleteView):
    """Delete a connection that the user owns."""


class ConnectionListApiRenameView(ConnectionListApiActionMixin, SmarterListApiRenameView):
    """Rename a connection that the user owns."""
