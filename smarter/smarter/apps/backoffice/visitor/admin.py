"""Django admin configuration of the visitor app: the visitors, their profiles and the dossiers of what they voted on."""

from smarter.apps.core.account.admin_site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .models import ContentDossier, Visitor, VisitorPreference


class VisitorAdmin(SmarterCustomerModelAdmin):
    """Visitor model admin: the visitors whose tastes an LLMClient profiles, by their hashes, never their ids."""

    model = Visitor
    search_fields = ("llmclient__name",)
    readonly_fields = ("created_at", "updated_at")
    list_display = [field.name for field in Visitor._meta.fields]
    list_filter = ("signed_in",)
    date_hierarchy = "last_seen_at"

    def get_queryset(self, request):
        """
        Return the visitors of the LLMClients that the request's user owns, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        llmclients = LLMClient.objects.with_ownership_permission_for(user=user)
        return qs.filter(llmclient__in=llmclients)


class VisitorPreferenceAdmin(SmarterCustomerModelAdmin):
    """VisitorPreference model admin: the rows of the visitors' profiles."""

    model = VisitorPreference
    search_fields = ("trait", "value")
    readonly_fields = ("created_at", "updated_at")
    list_display = [field.name for field in VisitorPreference._meta.fields]
    list_filter = ("trait",)

    def get_queryset(self, request):
        """
        Return the profiles of the visitors of the LLMClients that the request's user owns, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        llmclients = LLMClient.objects.with_ownership_permission_for(user=user)
        return qs.filter(visitor__llmclient__in=llmclients)


class ContentDossierAdmin(SmarterCustomerModelAdmin):
    """ContentDossier model admin: what Smarter learned about the content that visitors voted on."""

    model = ContentDossier
    search_fields = ("url", "llmclient__name")
    readonly_fields = ("created_at", "updated_at")
    list_display = [field.name for field in ContentDossier._meta.fields]
    list_filter = ("kind",)
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the dossiers of the LLMClients that the request's user owns, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        llmclients = LLMClient.objects.with_ownership_permission_for(user=user)
        return qs.filter(llmclient__in=llmclients)


smarter_restricted_admin_site.register(ContentDossier, ContentDossierAdmin)
smarter_restricted_admin_site.register(Visitor, VisitorAdmin)
smarter_restricted_admin_site.register(VisitorPreference, VisitorPreferenceAdmin)
