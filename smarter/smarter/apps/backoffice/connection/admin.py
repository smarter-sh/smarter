# pylint: disable=C0114,C0115
"""
The Django admin pages of the SqlConnection and ApiConnection models.

Both are registered with Smarter's own admin site,
:data:`~smarter.apps.core.account.admin.site.smarter_restricted_admin_site`. Each lists only the connections that the
signed-in user may manage.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    ApiConnection,
    SqlConnection,
)

logger = logging.getSmarterLogger(__name__)


# Register your models here.


class SqlConnectionAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin page of the SqlConnection model.

    The list shows each connection's owner, database engine, host, database and username. It never shows the password,
    which is stored in a Smarter Secret.
    """

    model = SqlConnection
    search_fields = ("name", "description", "hostname", "database", "user_profile__user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_display = (
        "created_at",
        "user_profile",
        "name",
        "db_engine",
        "hostname",
        "database",
        "username",
        "updated_at",
    )

    def get_queryset(self, request):
        """
        Return the SqlConnections that the signed-in user may manage.

        :param request: The admin page's request.
        :returns: The SqlConnections. The queryset is empty for a user who isn't signed in.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()

        return SqlConnection.objects.with_ownership_permission_for(user=user).filter(id__in=qs)


class ApiConnectionAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin page of the ApiConnection model.

    The list shows each connection's owner and base url, and the Secret that holds its api key, but not the key itself.
    """

    model = ApiConnection
    search_fields = ("name", "description", "base_url", "user_profile__user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_display = (
        "created_at",
        "user_profile",
        "name",
        "base_url",
        "api_key",
        "updated_at",
    )

    def get_queryset(self, request):
        """
        Return the ApiConnections that the signed-in user may manage.

        :param request: The admin page's request.
        :returns: The ApiConnections. The queryset is empty for a user who isn't signed in.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()

        return ApiConnection.objects.with_ownership_permission_for(user=user).filter(id__in=qs)


smarter_restricted_admin_site.register(SqlConnection, SqlConnectionAdmin)
smarter_restricted_admin_site.register(ApiConnection, ApiConnectionAdmin)
