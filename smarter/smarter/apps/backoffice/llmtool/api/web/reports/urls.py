"""
URL configuration for the usage reports of an LLM tool (a plugin) or an Extension in the web console's api.

These are mounted at ``/api/web/llmtool/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the plugins that the user may read.
- ``usage/<plugin_id>/``: the usage report of a plugin.
- ``history/<plugin_id>/``: a page of its requests, newest first.
- ``extensions/summary/``: the usage of every one of the Extensions that the user may read.
- ``extensions/usage/<slug>/``: the usage report of an Extension.
- ``extensions/history/<slug>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.llmtool.api.web.reports.views import (
    ExtensionHistoryView,
    ExtensionSummaryView,
    ExtensionUsageView,
    PluginHistoryView,
    PluginSummaryView,
    PluginUsageView,
)
from smarter.apps.backoffice.llmtool.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class LLMToolReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of an LLM tool (a plugin) or an Extension in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{LLMToolReportsApiWebReverseNames.namespace}:{LLMToolReportsApiWebReverseNames.usage}",
            kwargs={"plugin_id": resource.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(PluginSummaryView.__name__)
    usage = to_snake_case(PluginUsageView.__name__)
    history = to_snake_case(PluginHistoryView.__name__)
    extension_summary = to_snake_case(ExtensionSummaryView.__name__)
    extension_usage = to_snake_case(ExtensionUsageView.__name__)
    extension_history = to_snake_case(ExtensionHistoryView.__name__)


urlpatterns = [
    path("summary/", PluginSummaryView.as_view(), name=LLMToolReportsApiWebReverseNames.summary),
    path("usage/<int:plugin_id>/", PluginUsageView.as_view(), name=LLMToolReportsApiWebReverseNames.usage),
    path("history/<int:plugin_id>/", PluginHistoryView.as_view(), name=LLMToolReportsApiWebReverseNames.history),
    path(
        "extensions/summary/", ExtensionSummaryView.as_view(), name=LLMToolReportsApiWebReverseNames.extension_summary
    ),
    path(
        "extensions/usage/<slug:slug>/",
        ExtensionUsageView.as_view(),
        name=LLMToolReportsApiWebReverseNames.extension_usage,
    ),
    path(
        "extensions/history/<slug:slug>/",
        ExtensionHistoryView.as_view(),
        name=LLMToolReportsApiWebReverseNames.extension_history,
    ),
]
