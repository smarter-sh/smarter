"""
Django admin configuration for the storage app.

Databases and FileStores are created and configured by applying manifests, so the admin exposes the state that Smarter
records about them, e.g. status and size, as read-only fields. The rows that a user can see are determined by resource
ownership and role.
"""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import Database, DatabaseScript, FileStore


class DatabaseScriptInline(admin.TabularInline):
    """A read-only inline that lists the SQL scripts of a Database."""

    model = DatabaseScript
    extra = 0
    can_delete = False
    fields = ["number", "name", "status", "approved_by", "approved_at", "finished_at"]
    readonly_fields = ["number", "name", "status", "approved_by", "approved_at", "finished_at"]

    def has_add_permission(self, request, obj=None):
        """
        Return False, because scripts cannot be added in the admin.

        Scripts are written by App Builder, and approved by the Database's owner in the web console.

        :param request: The request.
        :param obj: The Database whose page is displayed, or None on the page that adds one.
        :returns: False.
        """
        return False


class StoredDataAdmin(SmarterCustomerModelAdmin):
    """
    Base class for the Database and FileStore admins.

    Both kinds are configured with manifests. Visibility is determined by ownership and role.
    """

    list_display = ["name", "user_profile", "status", "size_bytes", "lifecycle", "last_used_at"]
    list_filter = ["status", "lifecycle", "is_full"]
    search_fields = ["name", "description"]
    ordering = ["name"]

    def get_readonly_fields(self, request, obj=None):
        """
        Return the timestamps and the fields that Smarter maintains, which cannot be edited.

        :param request: The request.
        :param obj: The resource whose page is displayed, or None on the page that adds one.
        :returns: The names of the fields.
        """
        return ("created_at", "updated_at", *self.model.STORAGE_FIELDS)

    def get_queryset(self, request):
        """
        Limit the queryset to the resources that the user is permitted to see, based on ownership and role.

        :param request: The request.
        :returns: The resources, or an empty queryset if the request has no authenticated user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        rows = super().get_queryset(request)
        if not isinstance(user, User):
            return rows.none()
        owned = self.model.objects.with_ownership_permission_for(user=user)
        return rows.filter(id__in=owned.values("id"))


class DatabaseAdmin(StoredDataAdmin):
    """Admin for the Database model."""

    model = Database
    # database_name encodes the owner's account and user id, and maps a database on the server to its row here.
    list_display = ["name", "database_name", "user_profile", "status", "size_bytes", "lifecycle", "last_used_at"]
    search_fields = ["name", "database_name", "description"]
    inlines = [DatabaseScriptInline]


class FileStoreAdmin(StoredDataAdmin):
    """Admin for the FileStore model."""

    model = FileStore


smarter_restricted_admin_site.register(Database, DatabaseAdmin)
smarter_restricted_admin_site.register(FileStore, FileStoreAdmin)

__all__ = ["DatabaseAdmin", "FileStoreAdmin", "admin"]
