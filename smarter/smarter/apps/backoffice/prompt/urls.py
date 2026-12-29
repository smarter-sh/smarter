"""
Django URL patterns for the prompt app: the Prompt Engineer's Workbench, at ``/workbench/``.

The workbench's pages, an LLMClient's manifest page, and the LLMClient's chat configuration, which
Smarter Chat also reads from the public api, ``/api/v1/llm-clients/<hashed_id>/config/``. The
endpoints that the workbench's React app calls are in the web console's api, at
``/api/web/prompt/``: see :mod:`smarter.apps.backoffice.prompt.api.web.urls`.
"""

from django.urls import path

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.detailviews import (
    LLMClientDetailView,
    PromptConfigView,
    PromptSandboxView,
    PromptWorkbenchView,
)
from .views.listview import (
    PromptListView,
)

app_name = namespace


class PromptReverseNames:
    """
    The url names of the Prompt Engineer's Workbench, ``/workbench/``.

    Each name is that of its view class in snake case. The endpoints that the pages' React apps call have names of their
    own: :class:`smarter.apps.backoffice.prompt.api.web.urls.PromptApiWebReverseNames`.

    .. code-block:: python

        from django.urls import reverse

        names = PromptReverseNames
        url = reverse(f"{names.namespace}:{names.manifest_by_hashed_id}", kwargs={"hashed_id": llmclient.hashed_id})
    """

    namespace = namespace
    """The namespace of the urls."""

    manifest_by_hashed_id = to_snake_case(LLMClientDetailView.__name__)
    """An LLMClient's manifest page."""

    chat_by_hashed_id = to_snake_case(PromptWorkbenchView.__name__)
    """An LLMClient's workbench."""

    config_by_hashed_id = to_snake_case(PromptConfigView.__name__)
    """The configuration of an LLMClient's chat."""

    sandbox_by_hashed_id = to_snake_case(PromptSandboxView.__name__)
    """The base url of an LLMClient's sandbox, which serves nothing itself."""

    listview = to_snake_case(PromptListView.__name__)
    """The LLMClient list page."""


urlpatterns = [
    path("", PromptListView.as_view(), name=PromptReverseNames.listview),
    path("llm-clients/<str:hashed_id>/", PromptSandboxView.as_view(), name=PromptReverseNames.sandbox_by_hashed_id),
    path(
        "llm-clients/<str:hashed_id>/manifest/",
        LLMClientDetailView.as_view(),
        name=PromptReverseNames.manifest_by_hashed_id,
    ),
    path(
        "llm-clients/<str:hashed_id>/prompt/",
        PromptWorkbenchView.as_view(),
        name=PromptReverseNames.chat_by_hashed_id,
    ),
    path(
        "llm-clients/<str:hashed_id>/config/", PromptConfigView.as_view(), name=PromptReverseNames.config_by_hashed_id
    ),
]
