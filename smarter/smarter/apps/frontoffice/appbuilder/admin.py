"""
Project administration: what the Django admin shows about App Builder's projects.

An administrator sometimes needs to know that a project exists, who owns it, and when it last changed, for example to
answer a support request. A project's name, description, design and decisions describe what the user is building, and
are private to the user. The Django admin therefore displays only a project's id, its owner and its two timestamps.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import AppProject


class AppProjectAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin page of :class:`~smarter.apps.frontoffice.appbuilder.models.AppProject`.

    Only a superuser sees any projects, and every field is read-only. An administrator finds a project by its owner's
    username or account number. The search excludes the project's name, because a search by name would reveal the names
    that the page omits.
    """

    model = AppProject
    fields = ("user_profile", "created_at", "updated_at")
    readonly_fields = ("user_profile", "created_at", "updated_at")
    list_display = ("id", "user_profile", "created_at", "updated_at")
    # search by owner only: searching by name would reveal the project names that the list omits.
    search_fields = ("user_profile__user__username", "user_profile__account__account_number")
    date_hierarchy = "updated_at"

    def get_queryset(self, request):
        """
        Return all projects for a superuser, and an empty queryset for any other user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if isinstance(user, User) and user.is_superuser:
            return qs
        return qs.none()


smarter_restricted_admin_site.register(AppProject, AppProjectAdmin)

__all__ = ["AppProjectAdmin"]
