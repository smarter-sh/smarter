# pylint: disable=W0212
"""Django admin configuration for the prompt app."""

from django.contrib import admin

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user

from .models import (
    ContentChoice,
    ContentChoiceAnswer,
    ExperimentAssignment,
    Feedback,
    Prompt,
    PromptMessage,
    PromptPluginUsage,
    PromptToolCall,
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


class PromptMessageAdmin(SmarterCustomerModelAdmin):
    """
    PromptMessage model admin: each message of a chat session's thread.

    This descends from Prompt, so visibility is determined by the parent Prompt and role.
    """

    model = PromptMessage
    search_fields = ("prompt__session_key", "prompt__llmclient__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = ["prompt", "sequence", "role", "created_at"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        """
        Return the messages of the Prompts that the request's user has ownership permission to see, or none for a.

        non-user.

        :param request: The admin HTTP request.
        :returns: The filtered queryset.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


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


smarter_restricted_admin_site.register(ContentChoice, ContentChoiceAdmin)
smarter_restricted_admin_site.register(ExperimentAssignment, ExperimentAssignmentAdmin)
smarter_restricted_admin_site.register(Feedback, FeedbackAdmin)
smarter_restricted_admin_site.register(Prompt, ChatAdmin)
smarter_restricted_admin_site.register(PromptMessage, PromptMessageAdmin)
smarter_restricted_admin_site.register(PromptPluginUsage, ChatPluginUsageAdmin)
smarter_restricted_admin_site.register(PromptToolCall, ChatToolCallHistoryAdmin)
