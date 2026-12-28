"""The Interviews' page in the Django admin, on the site that an account's own staff may use."""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import Interview


class InterviewAdmin(SmarterCustomerModelAdmin):
    """
    The Django admin's page of the Interviews that the signed-in user may manage.

    An Interview is a SAM resource, which people normally create and change with a manifest. This page lists them by
    name, and filters them by mode.
    """

    model = Interview

    readonly_fields = ("created_at", "updated_at")
    list_display = ["name", "user_profile", "mode", "updated_at"]
    list_filter = ["mode"]
    search_fields = ["name", "description"]
    ordering = ["name"]

    def get_queryset(self, request):
        """
        Return the Interviews that the signed-in user has ownership permission for.

        :param request: The request, whose user decides which Interviews are listed.
        :returns: The Interviews, or none for a user that isn't a :class:`~smarter.apps.core.account.models.User`.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=Interview.objects.with_ownership_permission_for(user=user).values("id"))


smarter_restricted_admin_site.register(Interview, InterviewAdmin)

__all__ = ["InterviewAdmin", "admin"]
