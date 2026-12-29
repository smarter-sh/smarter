# pylint: disable=W0707,W0718,C0115,W0613
"""
Prompt history views for smarter api.

They are mounted at ``/api/v1/prompts/history/``, and return the chat sessions, tool calls and
plugin usage of the sessions whose user the requesting user may manage, as the models of
:mod:`smarter.apps.backoffice.prompt.contract.history`: their own sessions, the sessions of their account's
users for an account admin, and every session for a superuser. A session holds a user's
conversation, so a user never reads another account's, nor the platform's.
"""

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.prompt.api.v1.serializers import (
    PromptPluginUsageSerializer,
    PromptSerializer,
    PromptToolCallSerializer,
)
from smarter.apps.backoffice.prompt.contract.history import (
    PromptHistoryApiPluginUsage,
    PromptHistoryApiSession,
    PromptHistoryApiToolCall,
)
from smarter.apps.backoffice.prompt.models import (
    Prompt,
    PromptPluginUsage,
    PromptToolCall,
)
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.apps.core.platform.api.contract import ContractListMixin


def sessions_for_user(user) -> QuerySet[Prompt]:
    """
    Return the chat sessions whose user another user may manage, newest first.

    :param user: The requesting user.
    :returns: The sessions.
    """
    return Prompt.objects.with_ownership_permission_for(user).order_by("-pk")


def tool_calls_for_user(user) -> QuerySet[PromptToolCall]:
    """
    Return the tool calls of the chat sessions that a user may manage, newest first.

    :param user: The requesting user.
    :returns: The tool calls, with their sessions.
    """
    return PromptToolCall.objects.filter(prompt__in=sessions_for_user(user)).select_related("prompt").order_by("-pk")


def plugin_usage_for_user(user) -> QuerySet[PromptPluginUsage]:
    """
    Return the uses of plugins in the chat sessions that a user may manage, newest first.

    :param user: The requesting user.
    :returns: The plugin usage, with their sessions and plugins.
    """
    return (
        PromptPluginUsage.objects.filter(prompt__in=sessions_for_user(user))
        .select_related("prompt", "plugin__user_profile__user", "plugin__user_profile__account")
        # django-stubs doesn't know taggit's TaggableManager, which is untyped, as a relation.
        .prefetch_related("plugin__tags")  # type: ignore[misc]
        .order_by("-pk")
    )


class ChatToolCallHistoryListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    The list of the tool calls of the user's chat sessions, each a :class:`PromptHistoryApiToolCall`.

    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` converts each row to the contract's model.
    """

    serializer_class = PromptToolCallSerializer
    contract_model = PromptHistoryApiToolCall

    def get_queryset(self):
        """
        Return the tool calls of the chat sessions that the requesting user may manage.

        :returns: The tool calls, newest first.
        """
        return tool_calls_for_user(self.request.user)


class ChatToolCallHistoryView(SmarterAuthenticatedAPIView):
    """A tool call of the user's chat sessions: a :class:`PromptHistoryApiToolCall`."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the tool call whose id is ``kwargs["pk"]``, if the requesting user may manage its session.

        :param request: The authenticated request.
        :param args: Unused positional arguments.
        :param kwargs: The url's keyword arguments, with ``pk``, the tool call's id.
        :returns: A response whose body is the tool call as a :class:`PromptHistoryApiToolCall`.
        :raises django.http.Http404: when no such tool call is visible to the user.
        """
        instance = get_object_or_404(tool_calls_for_user(request.user), pk=kwargs["pk"])
        return Response(PromptHistoryApiToolCall.from_model(instance).model_dump(mode="json"))


class PluginUsageHistoryListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    The list of the uses of plugins in the user's chat sessions, each a :class:`PromptHistoryApiPluginUsage`.

    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` converts each row, with :meth:`item`.
    """

    serializer_class = PromptPluginUsageSerializer
    contract_model = PromptHistoryApiPluginUsage

    def item(self, row):
        """
        Return one use of a plugin, as the response contains it.

        :param row: The :class:`~smarter.apps.backoffice.prompt.models.PromptPluginUsage`.
        :returns: The use, whose plugin's ``canDelete`` is the requesting user's.
        """
        return PromptHistoryApiPluginUsage.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self):
        """
        Return the uses of plugins in the chat sessions that the requesting user may manage.

        :returns: The uses, newest first.
        """
        return plugin_usage_for_user(self.request.user)


class PluginUsageHistoryView(SmarterAuthenticatedAPIView):
    """A plugin usage of the user's chat sessions: a :class:`PromptHistoryApiPluginUsage`."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the plugin usage whose id is ``kwargs["pk"]``, if the requesting user may manage its session.

        :param request: The authenticated request.
        :param args: Unused positional arguments.
        :param kwargs: The url's keyword arguments, with ``pk``, the plugin usage's id.
        :returns: A response whose body is the plugin usage as a :class:`PromptHistoryApiPluginUsage`.
        :raises django.http.Http404: when no such plugin usage is visible to the user.
        """
        instance = get_object_or_404(plugin_usage_for_user(request.user), pk=kwargs["pk"])
        return Response(PromptHistoryApiPluginUsage.from_model(instance, request.user).model_dump(mode="json"))


class ChatHistoryListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    The list of the user's chat sessions, each a :class:`PromptHistoryApiSession`.

    :class:`~smarter.apps.core.platform.api.contract.ContractListMixin` converts each row to the contract's model.
    """

    serializer_class = PromptSerializer
    contract_model = PromptHistoryApiSession

    def get_queryset(self):
        """
        Return the chat sessions that the requesting user may manage.

        :returns: The sessions, newest first.
        """
        return sessions_for_user(self.request.user)


class ChatHistoryView(SmarterAuthenticatedAPIView):
    """One of the user's chat sessions, by its id: a :class:`PromptHistoryApiSession`."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the chat session whose id is ``kwargs["pk"]``, if the requesting user may manage its session.

        :param request: The authenticated request.
        :param args: Unused positional arguments.
        :param kwargs: The url's keyword arguments, with ``pk``, the chat session's id.
        :returns: A response whose body is the chat session as a :class:`PromptHistoryApiSession`.
        :raises django.http.Http404: when no such chat session is visible to the user.
        """
        instance = get_object_or_404(sessions_for_user(request.user), pk=kwargs["pk"])
        return Response(PromptHistoryApiSession.from_model(instance).model_dump(mode="json"))
