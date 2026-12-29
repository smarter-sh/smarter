"""
Url patterns of a Proxy's reports in the web console's api, mounted at ``/api/web/proxy/reports/``.

- ``usage/<proxy id>/``: the Usage tab's report. See :mod:`smarter.apps.backoffice.proxy.api.web.reports.usage`.
- ``history/<proxy id>/``: the History tab's pages of requests. See
  :mod:`smarter.apps.backoffice.proxy.api.web.reports.history`.

See :doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.proxy.const import namespace as proxy_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

from .history import ProxyHistoryView
from .usage import ProxyUsageView

app_name = namespace


class ProxyReportsApiWebReverseNames:
    """
    The url names of a Proxy's reports in the web console's api.

    .. code-block:: python

        from django.urls import reverse

        names = ProxyReportsApiWebReverseNames
        url = reverse(f"{names.namespace}:{names.usage}", kwargs={"proxy_id": proxy.pk})
    """

    namespace = f"{path_namespace}:{proxy_namespace}:{namespace}"
    """The full namespace of the urls."""

    usage = to_snake_case(ProxyUsageView.__name__)
    """The report of a Proxy's usage."""

    history = to_snake_case(ProxyHistoryView.__name__)
    """The pages of a Proxy's requests."""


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
