"""
URL configuration for the Smarter cli's usage reports in the web console's api.

These are mounted at ``/api/web/cli/reports/``. See :mod:`smarter.apps.backoffice.api.web.cli.reports.views` for their query
strings and answers.

- ``usage/``: the cli's usage report.
- ``history/``: a page of its commands, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.api.v1.cli.const import namespace as app_namespace
from smarter.apps.backoffice.api.web.cli.reports.views import (
    CliHistoryView,
    CliUsageView,
)
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class CliReportsApiWebReverseNames:
    """
    Reverse view names for the Smarter cli's usage reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(f"{CliReportsApiWebReverseNames.namespace}:{CliReportsApiWebReverseNames.usage}")
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    usage = to_snake_case(CliUsageView.__name__)
    history = to_snake_case(CliHistoryView.__name__)


urlpatterns = [
    path("usage/", CliUsageView.as_view(), name=CliReportsApiWebReverseNames.usage),
    path("history/", CliHistoryView.as_view(), name=CliReportsApiWebReverseNames.history),
]
