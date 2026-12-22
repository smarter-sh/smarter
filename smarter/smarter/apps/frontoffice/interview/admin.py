"""Admin configuration for the interview app."""

from django.contrib import admin

from smarter.apps.core.account.admin_site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import Interview


class InterviewAdmin(SmarterCustomerModelAdmin):
    """
    Interview model admin.

    This is a primary Smarter resource, that descends directly from MetaDataWithOwnershipModel. Visibility of
    Interviews is determined by ownership and role. Interviews are configured with manifests.
    """

    model = Interview

    readonly_fields = ("created_at", "updated_at")
    list_display = ["name", "user_profile", "mode", "updated_at"]
    list_filter = ["mode"]
    search_fields = ["name", "description"]
    ordering = ["name"]

    def get_queryset(self, request):
        """Visibility is determined by ownership and role."""
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=Interview.objects.with_ownership_permission_for(user=user).values("id"))


smarter_restricted_admin_site.register(Interview, InterviewAdmin)

__all__ = ["InterviewAdmin", "admin"]
