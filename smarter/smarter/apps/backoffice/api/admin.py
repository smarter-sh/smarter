"""
The API app's model admins, on the Smarter admin site.

- :class:`~smarter.apps.backoffice.api.models.RepositoryApply`: registered with :class:`RepositoryApplyAdmin`
  (superuser-only, read-only), with its manifests inline.
"""

from django.contrib import admin

from smarter.apps.backoffice.api.models import RepositoryApply, RepositoryApplyManifest
from smarter.apps.core.account.admin_site import (
    SmarterSuperUserOnlyModelAdmin,
    smarter_restricted_admin_site,
)


class RepositoryApplyManifestInline(admin.TabularInline):
    """The manifests of a batch apply, read-only, in the order in which they were applied."""

    model = RepositoryApplyManifest
    extra = 0
    can_delete = False
    fields = ("position", "path", "kind", "name", "status", "message")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        """
        Refuse to add rows in the admin.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False


class RepositoryApplyAdmin(SmarterSuperUserOnlyModelAdmin):
    """
    The batch applies that users started from the Apply page, read-only, for superusers who investigate one.

    See :mod:`smarter.apps.backoffice.api.repositories.apply`.
    """

    model = RepositoryApply
    inlines = [RepositoryApplyManifestInline]
    list_display = ("created_at", "url", "user_profile", "status", "completed_at")
    list_filter = ("status",)
    search_fields = ("url",)
    date_hierarchy = "created_at"

    def get_readonly_fields(self, request, obj=None):
        """
        Make every field read-only: rows are written by the platform, never in the admin.

        :param request: The admin request.
        :param obj: The row being viewed, or None.
        :returns: The names of all of the model's fields.
        """
        # pylint: disable=protected-access
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request, obj=None):
        """
        Refuse to add rows in the admin.

        :param request: The admin request.
        :param obj: Unused.
        :returns: False.
        """
        return False


smarter_restricted_admin_site.register(RepositoryApply, RepositoryApplyAdmin)
