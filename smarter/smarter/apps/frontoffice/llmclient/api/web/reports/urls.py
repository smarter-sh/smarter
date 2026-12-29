"""
The urls of the usage reports of the LLMClients in the web console's API, under ``/api/web/llmclient/reports/``.

- ``summary/``: the usage of each LLMClient that the user may read.
- ``usage/<llmclient_id>/``: the usage report of one LLMClient.
- ``history/<llmclient_id>/``: a page of its requests, newest first.

:mod:`smarter.apps.core.account.reports.engine.views` documents their query strings and responses. See also
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.const import namespace as app_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

from .views import (
    LLMClientHistoryView,
    LLMClientSummaryView,
    LLMClientUsageView,
)

app_name = namespace


class LLMClientReportsApiWebReverseNames:
    """
    The names of the urls of this module, for ``reverse()``.

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{LLMClientReportsApiWebReverseNames.namespace}:{LLMClientReportsApiWebReverseNames.usage}",
            kwargs={"llmclient_id": llmclient.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(LLMClientSummaryView.__name__)
    usage = to_snake_case(LLMClientUsageView.__name__)
    history = to_snake_case(LLMClientHistoryView.__name__)


urlpatterns = [
    path("summary/", LLMClientSummaryView.as_view(), name=LLMClientReportsApiWebReverseNames.summary),
    path("usage/<int:llmclient_id>/", LLMClientUsageView.as_view(), name=LLMClientReportsApiWebReverseNames.usage),
    path(
        "history/<int:llmclient_id>/", LLMClientHistoryView.as_view(), name=LLMClientReportsApiWebReverseNames.history
    ),
]
