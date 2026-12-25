"""
Django admin configuration of the App Builder app.

An operator sees that a project exists, whose it is and when it last changed. Its name, design and decisions are
private to the person who builds the app, so they are left out.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import AppProject


class AppProjectAdmin(SmarterCustomerModelAdmin):
    """AppProject model admin: who has a project, for a superuser."""

    model = AppProject
    fields = ("user_profile", "created_at", "updated_at")
    readonly_fields = ("user_profile", "created_at", "updated_at")
    list_display = ("id", "user_profile", "created_at", "updated_at")
    # by its owner only: a search of the names would tell what the list leaves out.
    search_fields = ("user_profile__user__username", "user_profile__account__account_number")
    date_hierarchy = "updated_at"

    def get_queryset(self, request):
        """
        Return every project for a superuser, and none for anyone else.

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
