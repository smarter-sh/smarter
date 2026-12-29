# pylint: disable=W0212
"""
The Django admin pages of the prompt app's models.

A chat session has an owner, and the other models belong to a session. Each page lists only the rows of the sessions
that the signed-in user may manage.
"""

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
    """The admin page of the chat sessions, :class:`~smarter.apps.backoffice.prompt.models.Prompt`."""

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
    """The admin page of the messages of the chat sessions' threads."""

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
        Return the messages of the chat sessions that the signed-in user may manage.

        :param request: The admin's request.
        :returns: The messages. The queryset is empty for a user who isn't signed in.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


class ChatPluginUsageAdmin(SmarterCustomerModelAdmin):
    """The admin page of the uses of plugins in chat sessions."""

    model = PromptPluginUsage
    search_fields = ("prompt__session_key", "plugin__name")

    readonly_fields = (
        "created_at",
        "updated_at",
    )
    list_display = [field.name for field in PromptPluginUsage._meta.fields]

    def get_queryset(self, request):
        """
        Return the uses of plugins of the chat sessions that the signed-in user may manage.

        :param request: The admin's request.
        :returns: The uses of plugins. The queryset is empty for a user who isn't signed in.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


class ChatToolCallHistoryAdmin(SmarterCustomerModelAdmin):
    """The admin page of the tool calls that LLMs made in chat sessions."""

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
        Return the tool calls of the chat sessions that the signed-in user may manage.

        :param request: The admin's request.
        :returns: The tool calls. The queryset is empty for a user who isn't signed in.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        prompts = Prompt.objects.with_ownership_permission_for(user=user)
        return qs.filter(prompt__in=prompts)


class FeedbackAdmin(SmarterCustomerModelAdmin):
    """The admin page of the votes on the LLMs' messages, which can be filtered by vote."""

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
    """The admin page of the questions that chat sessions asked, with the answer on the question's page."""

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
    """The admin page of the variants that A/B tests assigned to chat sessions."""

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
