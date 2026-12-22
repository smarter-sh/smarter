"""
URL configuration for the usage reports of an LLMClient in the web console's api.

These are mounted at ``/api/web/llmclient/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the LLMClients that the user may read.
- ``usage/<llmclient_id>/``: the usage report of an LLMClient.
- ``history/<llmclient_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.api.web.reports.views import (
    LLMClientHistoryView,
    LLMClientSummaryView,
    LLMClientUsageView,
)
from smarter.apps.frontoffice.llmclient.const import namespace as app_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class LLMClientReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of an LLMClient in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{LLMClientReportsApiWebReverseNames.namespace}:{LLMClientReportsApiWebReverseNames.usage}",
            kwargs={"llmclient_id": resource.pk},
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
