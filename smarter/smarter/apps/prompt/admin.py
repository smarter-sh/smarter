# pylint: disable=W0212
"""Django admin configuration for the prompt app."""

from django.contrib import admin

from smarter.apps.account.models import User, get_resolved_user
from smarter.apps.dashboard.admin import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.llmclient.models import LLMClient

from .models import (
    ContentChoice,
    ContentChoiceAnswer,
    ContentDossier,
    ExperimentAssignment,
    Feedback,
    Prompt,
    PromptHistory,
    PromptPluginUsage,
    PromptToolCall,
    Visitor,
    VisitorPreference,
)


class ChatAdmin(SmarterCustomerModelAdmin):
    """
    Prompt model admin.

    This is a primary Smarter resource, that descends
    directly from MetaDataWithOwnershipModel. Visibility of Chats is
    determined by ownership and role.
    """

    model = Prompt
    search_fields = ("name", "session_key", "llmclient__name", "user_profile__user__username")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in Prompt._meta.fields]

    def get_queryset(self, request):
        """
        Return the Prompts that the request's user has ownership permission to see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return Prompt.objects.with_ownership_permission_for(user=user).filter(id__in=qs)


class ChatHistoryAdmin(SmarterCustomerModelAdmin):
    """
    PromptHistory model admin.

    This descends from Prompt, so visibility is
    determined by the parent Prompt and role.
    """

    model = PromptHistory
    search_fields = ("prompt__session_key", "prompt__llmclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
        "prompt_history",
    )
    list_display = ["prompt", "prompt_history"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the PromptHistory rows of Prompts that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user).filter(id__in=qs)
        return PromptHistory.objects.filter(prompt__in=prompts)


class ChatPluginUsageAdmin(SmarterCustomerModelAdmin):
    """Plugin selection history model admin."""

    model = PromptPluginUsage
    search_fields = ("prompt__session_key", "plugin__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in PromptPluginUsage._meta.fields]

    def get_queryset(self, request):
        """
        Return the PromptPluginUsage rows of Prompts that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user).filter(id__in=qs)
        return PromptPluginUsage.objects.filter(prompt__in=prompts)


class ChatToolCallHistoryAdmin(SmarterCustomerModelAdmin):
    """Prompt tool call history model admin."""

    model = PromptToolCall
    search_fields = ("function_name", "prompt__session_key", "plugin__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in PromptToolCall._meta.fields]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the PromptToolCall rows of Prompts that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user).filter(id__in=qs)
        return PromptToolCall.objects.filter(prompt__in=prompts)


class FeedbackAdmin(SmarterCustomerModelAdmin):
    """Feedback model admin."""

    model = Feedback
    search_fields = ("message_id", "prompt__llmclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in Feedback._meta.fields]
    list_filter = ("vote",)
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the votes of the chat sessions that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


class ContentChoiceAnswerInline(admin.StackedInline):
    """The person's answer, on the page of the question."""

    model = ContentChoiceAnswer
    readonly_fields = (
        "created_at",
        "updated_at",
    )


class ContentChoiceAdmin(SmarterCustomerModelAdmin):
    """ContentChoice model admin."""

    model = ContentChoice
    search_fields = ("message_id", "question", "prompt__llmclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in ContentChoice._meta.fields]
    list_filter = ("kind", "experiment")
    date_hierarchy = "created_at"
    inlines = [ContentChoiceAnswerInline]

    def get_queryset(self, request):
        """
        Return the questions of the chat sessions that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


class ExperimentAssignmentAdmin(SmarterCustomerModelAdmin):
    """ExperimentAssignment model admin."""

    model = ExperimentAssignment
    search_fields = ("experiment", "variant", "prompt__llmclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in ExperimentAssignment._meta.fields]
    list_filter = ("experiment", "variant")
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the assignments of the chat sessions that the request's user may see, or none for a non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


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


smarter_restricted_admin_site.register(ContentChoice, ContentChoiceAdmin)
smarter_restricted_admin_site.register(ContentDossier, ContentDossierAdmin)
smarter_restricted_admin_site.register(ExperimentAssignment, ExperimentAssignmentAdmin)
smarter_restricted_admin_site.register(Feedback, FeedbackAdmin)
smarter_restricted_admin_site.register(Prompt, ChatAdmin)
smarter_restricted_admin_site.register(PromptHistory, ChatHistoryAdmin)
smarter_restricted_admin_site.register(PromptPluginUsage, ChatPluginUsageAdmin)
smarter_restricted_admin_site.register(PromptToolCall, ChatToolCallHistoryAdmin)
smarter_restricted_admin_site.register(Visitor, VisitorAdmin)
smarter_restricted_admin_site.register(VisitorPreference, VisitorPreferenceAdmin)
