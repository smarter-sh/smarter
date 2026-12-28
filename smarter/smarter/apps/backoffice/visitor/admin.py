"""
The Django admin pages of the visitor app, on which an account's staff inspect what their LLMClients learned.

They answer questions such as "why does this visitor get watercolor images?" or "was this image ever analyzed?":

- :class:`VisitorAdmin` lists the visitors.
- :class:`VisitorPreferenceAdmin` lists the rows of their profiles.
- :class:`ContentDossierAdmin` lists the labels of the content that they voted on.

None of these models has an owner of its own, so each page overrides ``get_queryset()`` to show only the rows of the
LLMClients that the user has ownership permission for. See
:class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin`.

:class:`~smarter.apps.backoffice.visitor.models.VisitorMemory` has no page: its rows are facts that a person told the
LLM about themselves, which is personal data.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.apps.frontoffice.llmclient.models import LLMClient

from .models import ContentDossier, Visitor, VisitorPreference


class VisitorAdmin(SmarterCustomerModelAdmin):
    """
    The admin page of the :class:`~smarter.apps.backoffice.visitor.models.Visitor` rows of an account's LLMClients.

    The list identifies a visitor by ``key``, a keyed hash, so it never shows who the person is. It can be searched by
    the LLMClient's name, filtered by whether the visitor is a signed-in user of the embedding application, and browsed
    by the date of their last visit.

    Deleting a row deletes the visitor's preferences and memories with it.
    """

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
    """
    The admin page of the visitors' profiles: how often they liked and disliked each trait.

    A visitor's rows are their profile. The list can be searched by trait and by value, e.g. ``watercolor``, and
    filtered by trait.

    An edit lasts only until the visitor's next vote, when the worker counts the whole profile again and replaces its
    rows.
    """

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
    """
    The admin page of the content dossiers: the labels of the content that visitors voted on.

    The list can be searched by an image's url and by the LLMClient's name, and filtered by the kind of content. A
    dossier whose ``analyzed_at`` is empty is still waiting for its analysis, and one with a date and no traits was
    analyzed without a result, e.g. because the LLM call failed.
    """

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
