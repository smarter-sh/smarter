"""
URL configuration for a Proxy's reports in the web console's api.

These are mounted at ``/api/web/proxy/reports/``, from :mod:`smarter.apps.backoffice.proxy.api.web.urls`, and a Proxy's
report tabs call them:

- ``usage/<proxy id>/``: the Usage tab's report. See :mod:`smarter.apps.backoffice.proxy.api.web.reports.usage`.
- ``history/<proxy id>/``: the History tab's pages of requests. See :mod:`smarter.apps.backoffice.proxy.api.web.reports.history`.

A new report is a new path here, beside the others, under the same ``reports/`` root.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.proxy.api.web.reports.history import ProxyHistoryView
from smarter.apps.backoffice.proxy.api.web.reports.usage import ProxyUsageView
from smarter.apps.backoffice.proxy.const import namespace as proxy_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class ProxyReportsApiWebReverseNames:
    """
    Reverse view names for a Proxy's reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ProxyReportsApiWebReverseNames.namespace}:{ProxyReportsApiWebReverseNames.usage}",
            kwargs={"proxy_id": proxy.pk},
        )
    """

    namespace = f"{path_namespace}:{proxy_namespace}:{namespace}"

    usage = to_snake_case(ProxyUsageView.__name__)
    history = to_snake_case(ProxyHistoryView.__name__)


urlpatterns = [
    path(
        "usage/<int:proxy_id>/",
        ProxyUsageView.as_view(),
        name=ProxyReportsApiWebReverseNames.usage,
    ),
    path(
        "history/<int:proxy_id>/",
        ProxyHistoryView.as_view(),
        name=ProxyReportsApiWebReverseNames.history,
    ),
]
