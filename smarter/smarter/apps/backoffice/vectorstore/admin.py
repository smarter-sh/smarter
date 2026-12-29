"""
The Django admin of vectorstores, with their documents and snapshots.

It is registered with the restricted admin site, where each user sees only the vectorstores that they may manage.
"""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import VectorstoreDocument, VectorstoreMeta, VectorstoreSnapshot


class VectorstoreDocumentInline(admin.TabularInline):
    """The documents of a vectorstore, read-only and without their content."""

    model = VectorstoreDocument
    extra = 0
    fields = ("name", "source", "content_type", "status", "chunk_count", "loaded_at", "status_message")
    readonly_fields = fields
    can_delete = False
    show_change_link = False


class VectorstoreSnapshotInline(admin.TabularInline):
    """The snapshots, or backups, of a vectorstore, read-only."""

    model = VectorstoreSnapshot
    extra = 0
    fields = ("name", "status", "size_bytes", "vector_count", "scheduled", "created_at")
    readonly_fields = fields
    can_delete = False


class VectorstoreAdmin(SmarterCustomerModelAdmin):
    """
    The admin of vectorstores.

    A manifest creates a vectorstore, and Smarter records its state, so the spec and the state are read-only here. A
    user sees only the vectorstores that :meth:`get_queryset` returns.
    """

    model = VectorstoreMeta
    search_fields = ("name", "description", "index_name", "embeddings_model", "user_profile__user__username")
    inlines = [VectorstoreDocumentInline, VectorstoreSnapshotInline]
    readonly_fields = (
        "created_at",
        "updated_at",
        "spec",
        "status",
        "status_message",
        "index_name",
        "endpoint_url",
        "api_key_secret",
        "vector_count",
        "stats",
        "deployed_at",
        "last_checked_at",
        "last_snapshot_at",
        "last_maintenance_at",
    )
    list_display = [
        "name",
        "user_profile",
        "backend",
        "hosting",
        "status",
        "vector_count",
        "embeddings_provider",
        "embeddings_model",
        "updated_at",
    ]
    list_filter = ("backend", "hosting", "status")
    ordering = ["-updated_at"]

    def get_queryset(self, request):
        """
        Return the vectorstores that the request's user may manage.

        These are the user's own, those of the account that they administer, or, for a superuser, all of them.

        :param request: The admin's request.
        :returns: The vectorstores, or none for a request without a user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return VectorstoreMeta.objects.with_ownership_permission_for(user=user).filter(id__in=qs)


smarter_restricted_admin_site.register(VectorstoreMeta, VectorstoreAdmin)
