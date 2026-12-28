# pylint: disable=W0212
"""
The Django admin of the LLMClient app's models.

A staff user sees the LLMClients that they have ownership permission for, and the requests, API keys, plugins,
Extensions, MCPClients, Vectorsearches and agents of those LLMClients. A superuser sees all of them. The related models
have no owner of their own, so each admin filters its rows by the LLMClient that they belong to.

See :class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin` for the permissions.
"""

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.lib import logging

from .models import (
    LLMClient,
    LLMClientAgent,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientRequests,
    LLMClientVectorsearches,
)

logger = logging.getSmarterLogger(__name__)


class LLMClientAdmin(SmarterCustomerModelAdmin):
    """The admin of the LLMClients, with their url, mode, and the status of their deployment."""

    model = LLMClient
    search_fields = ("name", "description", "provider", "default_model", "user_profile__user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [
        "name",
        "user_profile",
        "url",
        "deployed",
        "mode",
        "ready",
        "dns_verification_status",
        "tls_certificate_issuance_status",
        "created_at",
        "updated_at",
    ]
    ordering = ["-updated_at"]

    def ready(self, obj: LLMClient) -> bool:
        """
        Return whether the LLMClient can answer prompts, for the list's ``ready`` column.

        :param obj: The LLMClient of the row.
        :returns: True for an LLMClient in sandbox mode, or one that is deployed, with verified DNS and an issued
            certificate.
        """
        return obj.ready

    def mode(self, obj: LLMClient) -> str:
        """
        Return the mode in which the LLMClient runs at its current url, for the list's ``mode`` column.

        :param obj: The LLMClient of the row.
        :returns: ``sandbox``, ``custom``, ``default`` or ``unknown``.
        """
        return obj.mode(obj.url)

    def get_queryset(self, request):
        """
        Return the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClients. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return LLMClient.objects.with_ownership_permission_for(user=user)


class LLMClientRequestsAdmin(SmarterCustomerModelAdmin):
    """The admin of the requests that the LLMClients received, by date."""

    model = LLMClientRequests
    search_fields = ("llmclient__name", "session_key")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in LLMClientRequests._meta.fields]

    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the requests to the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The requests. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientAPIKeyAdmin(SmarterCustomerModelAdmin):
    """The admin of the API keys that are attached to LLMClients."""

    model = LLMClientAPIKey
    search_fields = ("llmclient__name", "api_key__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in LLMClientAPIKey._meta.fields]

    def get_queryset(self, request):
        """
        Return the API keys of the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientAPIKey rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientPluginAdmin(SmarterCustomerModelAdmin):
    """The admin of the plugins that are attached to LLMClients."""

    model = LLMClientPlugin
    search_fields = ("llmclient__name", "plugin_meta__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in LLMClientPlugin._meta.fields]

    def get_queryset(self, request):
        """
        Return the plugins of the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientPlugin rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()

        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientExtensionsAdmin(SmarterCustomerModelAdmin):
    """The admin of the Extensions that are attached to LLMClients."""

    model = LLMClientExtensions
    search_fields = ("llmclient__name", "extension__slug", "extension__display_name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "extension", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the Extensions of the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientExtensions rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientMCPClientsAdmin(SmarterCustomerModelAdmin):
    """The admin of the MCPClients that are attached to LLMClients."""

    model = LLMClientMCPClients
    search_fields = ("llmclient__name", "mcpclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "mcpclient", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the MCPClients of the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientMCPClients rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientVectorsearchesAdmin(SmarterCustomerModelAdmin):
    """The admin of the Vectorsearches that are attached to LLMClients."""

    model = LLMClientVectorsearches
    search_fields = ("llmclient__name", "vectorsearch__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "vectorsearch", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the Vectorsearches of the LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientVectorsearches rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientAgentAdmin(SmarterCustomerModelAdmin):
    """The admin of the agents of LLMClients: the other LLMClients that an LLMClient can call as tools."""

    model = LLMClientAgent
    search_fields = ("llmclient__name", "agent__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "agent", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the agents of the calling LLMClients that the user has ownership permission for.

        :param request: The admin request.
        :returns: The LLMClientAgent rows. The queryset is empty if the request has no signed-in user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


smarter_restricted_admin_site.register(LLMClient, LLMClientAdmin)
smarter_restricted_admin_site.register(LLMClientAgent, LLMClientAgentAdmin)
smarter_restricted_admin_site.register(LLMClientAPIKey, LLMClientAPIKeyAdmin)
smarter_restricted_admin_site.register(LLMClientPlugin, LLMClientPluginAdmin)
smarter_restricted_admin_site.register(LLMClientExtensions, LLMClientExtensionsAdmin)
smarter_restricted_admin_site.register(LLMClientMCPClients, LLMClientMCPClientsAdmin)
smarter_restricted_admin_site.register(LLMClientRequests, LLMClientRequestsAdmin)
smarter_restricted_admin_site.register(LLMClientVectorsearches, LLMClientVectorsearchesAdmin)
