# pylint: disable=W0212
"""Admin configuration for the llmclient app."""

from smarter.apps.core.account.admin_site import (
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
    """
    LLMClient model admin.

    This is a primary
    Smarter resource, that descends directly from MetaDataWithOwnershipModel.
    Visibility of LLMClients is determined by ownership and role.
    """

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
        Show whether the LLMClient is ready to serve prompts.

        :param obj: The LLMClient in the changelist row.
        :returns: The LLMClient's ``ready`` property.
        """
        return obj.ready

    def mode(self, obj: LLMClient) -> str:
        """
        Show the mode the LLMClient runs in at its own url.

        :param obj: The LLMClient in the changelist row.
        :returns: The mode that ``LLMClient.mode()`` returns for the LLMClient's ``url``.
        """
        return obj.mode(obj.url)

    def get_queryset(self, request):
        """
        Return the LLMClients the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted LLMClients, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return LLMClient.objects.with_ownership_permission_for(user=user)


class LLMClientRequestsAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientRequests model admin.

    Descends from LLMClient, so visibility is
    determined by the parent LLMClient ownership and role.
    """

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
        Return the requests to the LLMClients that the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted requests, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientAPIKeyAdmin(SmarterCustomerModelAdmin):
    """LLMClientAPIKey model admin."""

    model = LLMClientAPIKey
    search_fields = ("llmclient__name", "api_key__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in LLMClientAPIKey._meta.fields]

    def get_queryset(self, request):
        """
        Return the api keys of the LLMClients that the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientPluginAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientPlugin model admin.

    Descends from LLMClient, so visibility is
    determined by the parent LLMClient and role.
    """

    model = LLMClientPlugin
    search_fields = ("llmclient__name", "plugin_meta__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in LLMClientPlugin._meta.fields]

    def get_queryset(self, request):
        """
        Return the LLMClient plugins whose LLMClient the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()

        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientExtensionsAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientExtensions model admin.

    Visibility is determined by ownership of the parent LLMClient, and role.
    """

    model = LLMClientExtensions
    search_fields = ("llmclient__name", "extension__slug", "extension__display_name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "extension", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the LLMClient extensions whose LLMClient the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientMCPClientsAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientMCPClients model admin.

    Visibility is determined by ownership of the parent LLMClient, and role.
    """

    model = LLMClientMCPClients
    search_fields = ("llmclient__name", "mcpclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "mcpclient", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the LLMClient MCP clients whose LLMClient the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientVectorsearchesAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientVectorsearches model admin.

    Visibility is determined by ownership of the parent LLMClient, and role.
    """

    model = LLMClientVectorsearches
    search_fields = ("llmclient__name", "vectorsearch__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "vectorsearch", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the LLMClient Vectorsearches whose LLMClient the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return qs.filter(llmclient__in=LLMClient.objects.with_ownership_permission_for(user=user))


class LLMClientAgentAdmin(SmarterCustomerModelAdmin):
    """
    LLMClientAgent model admin.

    Visibility is determined by ownership of the LLMClient that asks, and role.
    """

    model = LLMClientAgent
    search_fields = ("llmclient__name", "agent__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["llmclient", "agent", "created_at", "updated_at"]

    def get_queryset(self, request):
        """
        Return the LLMClient agents whose asking LLMClient the requesting user has ownership permission for.

        :param request: The admin request.
        :returns: The permitted rows, or an empty queryset if the user does not resolve to a ``User``.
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
