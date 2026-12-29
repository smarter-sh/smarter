# pylint: disable=W0212
"""Django admin configuration of the vectorsearch app."""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    Vectorsearch,
)

logger = logging.getSmarterLogger(__name__)


class VectorsearchAdmin(SmarterCustomerModelAdmin):
    """
    Admin for the Vectorsearch model.

    A user sees the Vectorsearches that they may manage: a superuser all of them, an account's administrator those of
    the account, and any other user their own.
    """

    model = Vectorsearch

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [
        "name",
        "user_profile",
        "description",
        "created_at",
        "updated_at",
    ]
    ordering = ["-updated_at"]

    def ready(self, obj: Vectorsearch) -> bool:
        """
        Return whether the Vectorsearch is ready.

        :param obj: The Vectorsearch.
        :returns: The Vectorsearch's ``ready`` property.
        """
        return obj.ready

    def mode(self, obj: Vectorsearch) -> str:
        """
        Return the mode of the Vectorsearch at its url.

        The Vectorsearch model has neither a ``mode()`` nor a ``url``, and no field of this admin uses this method.

        :param obj: The Vectorsearch.
        :returns: ``obj.mode(obj.url)``.
        """
        return obj.mode(obj.url)  # type: ignore

    def get_queryset(self, request):
        """
        Limit the queryset to the Vectorsearches that the user may manage.

        :param request: The request.
        :returns: The Vectorsearches, or an empty queryset if the request has no authenticated user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return Vectorsearch.objects.with_ownership_permission_for(user=user)


smarter_restricted_admin_site.register(Vectorsearch, VectorsearchAdmin)
