"""
The urls of the LLMClients in the REST API, under ``/api/v1/llm-clients/``.

- ``/``: the list of the LLMClients that the user may read.
- ``<id>/``: an LLMClient, and its ``plugins``, ``apikeys``, ``customdomains`` and ``extensions``, for superusers.
- ``<id>/config/``, ``prompt/``, ``feedback/``, ``transcription/`` and ``attachments/``: the chat APIs, which Smarter
  Chat calls in the workbench. A deployed LLMClient has them at its own host too (:mod:`smarter.urls.llmclients`).

An LLMClient is identified by its hashed id, e.g. ``rMTAwMDAyNwx``, or by its primary key. Its related resources have
urls only by primary key.
"""

from django.urls import path

from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptAttachmentView,
    PromptConfigView,
    PromptFeedbackView,
    PromptTranscriptionView,
)
from smarter.common.utils import to_snake_case

from .const import namespace
from .views.default import DefaultLLMClientApiView
from .views.views import (
    LLMClientAPIKeyListView,
    LLMClientAPIKeyView,
    LLMClientCustomDomainListView,
    LLMClientCustomDomainView,
    LLMClientExtensionsListView,
    LLMClientExtensionsView,
    LLMClientListView,
    LLMClientPluginListView,
    LLMClientPluginView,
    LLMClientView,
)

app_name = namespace
BY_ID = "by_id"
"""The suffix of the names of the urls that identify the LLMClient by its primary key."""

BY_HASHED_ID = "by_hashed_id"
"""The suffix of the names of the urls that identify the LLMClient by its hashed id."""


class LLMClientApiV1ReverseViews:
    """
    The names of the urls of this module, for ``reverse()``.

    Each name is the view's class name in snake case, with :data:`BY_ID` or :data:`BY_HASHED_ID` where a view has
    several urls.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{LLMClientApiV1ReverseViews.namespace}:{LLMClientApiV1ReverseViews.chat_config_view_by_hashed_id}",
            kwargs={"hashed_id": llmclient.hashed_id},
        )
    """

    namespace = f"api:{namespace}:llmclient"

    # reverse() by hashed_id
    # --------------------------------------------------------------------------
    llmclient_view_by_hashed_id = to_snake_case(LLMClientView.__name__) + BY_HASHED_ID
    chat_config_view_by_hashed_id = to_snake_case(PromptConfigView.__name__) + BY_HASHED_ID
    feedback_view_by_hashed_id = to_snake_case(PromptFeedbackView.__name__) + BY_HASHED_ID
    transcription_view_by_hashed_id = to_snake_case(PromptTranscriptionView.__name__) + BY_HASHED_ID
    attachment_view_by_hashed_id = to_snake_case(PromptAttachmentView.__name__) + BY_HASHED_ID
    default_llmclient_api_view_by_hashed_id = to_snake_case(DefaultLLMClientApiView.__name__) + BY_HASHED_ID

    # legacy reverse() references by llmclient_id
    # --------------------------------------------------------------------------
    chat_config_view_by_id = to_snake_case(PromptConfigView.__name__)
    feedback_view_by_id = to_snake_case(PromptFeedbackView.__name__) + BY_ID
    transcription_view_by_id = to_snake_case(PromptTranscriptionView.__name__) + BY_ID
    attachment_view_by_id = to_snake_case(PromptAttachmentView.__name__) + BY_ID
    default_llmclient_api_view_by_id = to_snake_case(DefaultLLMClientApiView.__name__)

    # currently no reverse() references to these named views.
    # --------------------------------------------------------------------------
    llmclient_list_view = to_snake_case(LLMClientListView.__name__)
    llmclient_view_by_id = to_snake_case(LLMClientView.__name__) + BY_ID
    llmclient_plugin_list_view_by_id = to_snake_case(LLMClientPluginListView.__name__) + BY_ID
    llmclient_plugin_view_by_id = to_snake_case(LLMClientPluginView.__name__) + BY_ID
    llmclient_api_key_list_view_by_id = to_snake_case(LLMClientAPIKeyListView.__name__) + BY_ID
    llmclient_api_key_view_by_id = to_snake_case(LLMClientAPIKeyView.__name__) + BY_ID
    llmclient_custom_domain_list_view_by_id = to_snake_case(LLMClientCustomDomainListView.__name__) + BY_ID
    llmclient_custom_domain_view_by_id = to_snake_case(LLMClientCustomDomainView.__name__) + BY_ID
    llmclient_extension_list_view_by_id = to_snake_case(LLMClientExtensionsListView.__name__) + BY_ID
    llmclient_extension_view_by_id = to_snake_case(LLMClientExtensionsView.__name__) + BY_ID


urlpatterns = [
    path("", LLMClientListView.as_view(), name=LLMClientApiV1ReverseViews.llmclient_list_view),
    # the paths by id come first: an id is also a str, so <str:hashed_id> would match it,
    # but a hashed id, which starts with 'r', never matches <int:...>.
    # --------------------------------------------------------------------------
    # paths by llmclient_id
    # --------------------------------------------------------------------------
    path("<int:llmclient_id>/", LLMClientView.as_view(), name=LLMClientApiV1ReverseViews.llmclient_view_by_id),
    path(
        "<int:llmclient_id>/config/",
        PromptConfigView.as_view(),
        name=LLMClientApiV1ReverseViews.chat_config_view_by_id,
    ),
    path(
        "<int:llmclient_id>/prompt/",
        DefaultLLMClientApiView.as_view(),
        name=LLMClientApiV1ReverseViews.default_llmclient_api_view_by_id,
    ),
    path(
        "<int:llmclient_id>/feedback/",
        PromptFeedbackView.as_view(),
        name=LLMClientApiV1ReverseViews.feedback_view_by_id,
    ),
    path(
        "<int:llmclient_id>/transcription/",
        PromptTranscriptionView.as_view(),
        name=LLMClientApiV1ReverseViews.transcription_view_by_id,
    ),
    path(
        "<int:llmclient_id>/attachments/",
        PromptAttachmentView.as_view(),
        name=LLMClientApiV1ReverseViews.attachment_view_by_id,
    ),
    # --------------------------------------------------------------------------
    # paths by llmclient_id that are not currently referenced by reverse()
    # in the codebase
    # --------------------------------------------------------------------------
    path("<int:llmclient_id>/prompt/config/", PromptConfigView.as_view(), name="chat_config_view_legacy"),
    path(
        "<int:llmclient_id>/plugins/",
        LLMClientPluginListView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_plugin_list_view_by_id,
    ),
    path(
        "<int:llmclient_id>/plugins/<int:plugin_id>/",
        LLMClientPluginView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_plugin_view_by_id,
    ),
    path(
        "<int:llmclient_id>/apikeys/",
        LLMClientAPIKeyListView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_api_key_list_view_by_id,
    ),
    path(
        "<int:llmclient_id>/apikeys/<int:apikey_id>/",
        LLMClientAPIKeyView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_api_key_view_by_id,
    ),
    path(
        "<int:llmclient_id>/customdomains",
        LLMClientCustomDomainListView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_custom_domain_list_view_by_id,
    ),
    path(
        "<int:llmclient_id>/customdomains/<int:customdomain_id>",
        LLMClientCustomDomainView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_custom_domain_view_by_id,
    ),
    path(
        "<int:llmclient_id>/extensions",
        LLMClientExtensionsListView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_extension_list_view_by_id,
    ),
    path(
        "<int:llmclient_id>/extensions/<int:extension_id>",
        LLMClientExtensionsView.as_view(),
        name=LLMClientApiV1ReverseViews.llmclient_extension_view_by_id,
    ),
    # --------------------------------------------------------------------------
    # paths by hashed_id
    # --------------------------------------------------------------------------
    path("<str:hashed_id>/", LLMClientView.as_view(), name=LLMClientApiV1ReverseViews.llmclient_view_by_hashed_id),
    path(
        "<str:hashed_id>/config/",
        PromptConfigView.as_view(),
        name=LLMClientApiV1ReverseViews.chat_config_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/prompt/",
        DefaultLLMClientApiView.as_view(),
        name=LLMClientApiV1ReverseViews.default_llmclient_api_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/feedback/",
        PromptFeedbackView.as_view(),
        name=LLMClientApiV1ReverseViews.feedback_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/transcription/",
        PromptTranscriptionView.as_view(),
        name=LLMClientApiV1ReverseViews.transcription_view_by_hashed_id,
    ),
    path(
        "<str:hashed_id>/attachments/",
        PromptAttachmentView.as_view(),
        name=LLMClientApiV1ReverseViews.attachment_view_by_hashed_id,
    ),
    # mcdaniel: this is a patch to keep the react component working with the new hashed_id urls.
    path("<str:hashed_id>/prompt/config/", PromptConfigView.as_view()),
]
