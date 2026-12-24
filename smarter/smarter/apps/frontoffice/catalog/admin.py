"""Admin configuration for the catalog app."""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import Catalog


class CatalogAdmin(SmarterCustomerModelAdmin):
    """
    Catalog model admin.

    This is a primary Smarter resource, that descends directly from MetaDataWithOwnershipModel. Visibility of
    Catalogs is determined by ownership and role. Catalogs are configured with manifests.
    """

    model = Catalog

    readonly_fields = ("created_at", "updated_at")
    list_display = ["name", "user_profile", "currency", "updated_at"]
    list_filter = ["currency"]
    search_fields = ["name", "description"]
    ordering = ["name"]

    def get_queryset(self, request):
        """Visibility is determined by ownership and role."""
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(id__in=Catalog.objects.with_ownership_permission_for(user=user).values("id"))


smarter_restricted_admin_site.register(Catalog, CatalogAdmin)

__all__ = ["CatalogAdmin", "admin"]
