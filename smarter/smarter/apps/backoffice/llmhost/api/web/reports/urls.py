"""
URL configuration for the LLMHosts report in the web console's api.

It is mounted at ``/api/web/llmhost/reports/``, from :mod:`smarter.apps.backoffice.llmhost.api.web.urls`, and the Reports page's
LLMHosts report calls it:

- ``summary/``: the LLMHosts and LLMHostComputes, and what they did and cost over a range of days.

See :mod:`smarter.apps.backoffice.llmhost.api.web.reports.views`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.llmhost.api.web.reports.views import LLMHostsReportView
from smarter.apps.backoffice.llmhost.const import namespace as llmhost_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class LLMHostReportsApiWebReverseNames:
    """
    Reverse view names for the LLMHosts report in the web console's api.

    Example
    -------
    .. code-block:: python

        from django.urls import reverse

        url = reverse(f"{LLMHostReportsApiWebReverseNames.namespace}:{LLMHostReportsApiWebReverseNames.summary}")
    """

    namespace = f"{path_namespace}:{llmhost_namespace}:{namespace}"

    summary = to_snake_case(LLMHostsReportView.__name__)


urlpatterns = [
    path("summary/", LLMHostsReportView.as_view(), name=LLMHostReportsApiWebReverseNames.summary),
]
