"""
Django admin configuration of the App Builder app.

The admin shows that a project exists, who owns it, and when it was last changed. A project's name, design and decisions
are private to its owner, so they are not displayed.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import AppProject


class AppProjectAdmin(SmarterCustomerModelAdmin):
    """Admin for :class:`~smarter.apps.frontoffice.appbuilder.models.AppProject`, showing only owners and timestamps."""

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
