"""Admin configuration for the storage app."""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import Database, DatabaseScript, FileStore


class DatabaseScriptInline(admin.TabularInline):
    """A Database's scripts, which are only read here."""

    model = DatabaseScript
    extra = 0
    can_delete = False
    fields = ["number", "name", "status", "approved_by", "approved_at", "finished_at"]
    readonly_fields = ["number", "name", "status", "approved_by", "approved_at", "finished_at"]

    def has_add_permission(self, request, obj=None):
        """Scripts are written by App Builder, and approved by the Database's owner."""
        return False


class StoredDataAdmin(SmarterCustomerModelAdmin):
    """What the admin of Databases and FileStores share.

    Both are configured with manifests, and who may see one is determined by ownership and role.
    """

    list_display = ["name", "user_profile", "status", "size_bytes", "lifecycle", "last_used_at"]
    list_filter = ["status", "lifecycle", "is_full"]
    search_fields = ["name", "description"]
    ordering = ["name"]

    def get_readonly_fields(self, request, obj=None):
        """What Smarter records of the stored data is only read here."""
        return ("created_at", "updated_at", *self.model.STORAGE_FIELDS)

    def get_queryset(self, request):
        """Visibility is determined by ownership and role."""
        user = get_resolved_user(request.user)  # type: ignore
        rows = super().get_queryset(request)
        if not isinstance(user, User):
            return rows.none()
        owned = self.model.objects.with_ownership_permission_for(user=user)
        return rows.filter(id__in=owned.values("id"))


class DatabaseAdmin(StoredDataAdmin):
    """Database model admin."""

    model = Database
    # the name on the server says whose a database is, and leads from the server's list back to this one.
    list_display = ["name", "database_name", "user_profile", "status", "size_bytes", "lifecycle", "last_used_at"]
    search_fields = ["name", "database_name", "description"]
    inlines = [DatabaseScriptInline]


class FileStoreAdmin(StoredDataAdmin):
    """FileStore model admin."""

    model = FileStore


smarter_restricted_admin_site.register(Database, DatabaseAdmin)
smarter_restricted_admin_site.register(FileStore, FileStoreAdmin)

__all__ = ["DatabaseAdmin", "FileStoreAdmin", "admin"]
