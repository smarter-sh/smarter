"""
Url patterns of version 1 of the prompt app's REST api, mounted at ``/api/v1/prompts/``.

- ``history/prompt/`` and ``history/prompt/<id>/``: the chat sessions.
- ``history/tool-calls/`` and ``history/tool-calls/<id>/``: the tool calls that LLMs made in them.
- ``history/plugin-usage/`` and ``history/plugin-usage/<id>/``: the plugins that they used.
- ``smarter/<provider_name>/``: reserved. Its view implements no method.

The chats themselves use an LLMClient's own api, ``/api/v1/llm-clients/``. Passthrough access to a provider's api is a
Proxy's: see :mod:`smarter.apps.backoffice.proxy`.
"""

from django.urls import path

from smarter.apps.backoffice.api.const import namespace as api_namespace
from smarter.apps.backoffice.api.v1.const import namespace as v1_namespace
from smarter.apps.backoffice.prompt.const import namespace as prompt_namespace

from .const import namespace
from .views.history import (
    ChatHistoryListView,
    ChatHistoryView,
    ChatToolCallHistoryListView,
    ChatToolCallHistoryView,
    PluginUsageHistoryListView,
    PluginUsageHistoryView,
)
from .views.smarter import SmarterChatApiViewSet

app_name = namespace


class PromptAPINamespace:
    """
    The url names of the prompt app's REST api.

    .. code-block:: python

        from django.urls import reverse

        names = PromptAPINamespace
        url = reverse(f"{names.namespace}:{names.chathistory}", kwargs={"pk": prompt.pk})
    """

    namespace = ":".join([api_namespace, v1_namespace, prompt_namespace])
    """The full namespace of the urls."""

    prompt = "prompt"
    """An unused name: the api has no such url."""

    chathistory_list = "chathistory_list"
    """The list of chat sessions."""

    chathistory = "chathistory"
    """One chat session, by its primary key."""

    chattoolcallhistory_list = "chattoolcallhistory_list"
    """The list of tool calls."""

    chattoolcallhistory = "chattoolcallhistory"
    """One tool call, by its primary key."""

    pluginusagehistory_list = "pluginusagehistory_list"
    """The list of uses of plugins."""

    pluginusagehistory = "pluginusagehistory"
    """One use of a plugin, by its primary key."""

    smarter = "smarter"
    """The reserved endpoint of a provider, by its name."""


urlpatterns = [
    path("history/prompt/", ChatHistoryListView.as_view(), name=PromptAPINamespace.chathistory_list),
    path(
        "history/prompt/<int:pk>/",
        ChatHistoryView.as_view(),
        name=PromptAPINamespace.chathistory,
    ),
    path(
        "history/tool-calls/", ChatToolCallHistoryListView.as_view(), name=PromptAPINamespace.chattoolcallhistory_list
    ),
    path(
        "history/tool-calls/<int:pk>/",
        ChatToolCallHistoryView.as_view(),
        name=PromptAPINamespace.chattoolcallhistory,
    ),
    path(
        "history/plugin-usage/", PluginUsageHistoryListView.as_view(), name=PromptAPINamespace.pluginusagehistory_list
    ),
    path(
        "history/plugin-usage/<int:pk>/",
        PluginUsageHistoryView.as_view(),
        name=PromptAPINamespace.pluginusagehistory,
    ),
    path("smarter/<str:provider_name>/", SmarterChatApiViewSet.as_view(), name=PromptAPINamespace.smarter),
]
