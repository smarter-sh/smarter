"""
URL configuration for the Smarter cli's endpoints in the web console's api.

These are mounted at ``/api/web/cli/``. The cli's usage reports are under ``reports/``:
:mod:`smarter.apps.api.web.cli.reports.urls`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.api.v1.cli.const import namespace
from smarter.apps.api.web.cli.reports import urls as reports_web_urls
from smarter.apps.api.web.const import path_namespace
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class CliApiWebReverseNames:
    """
    Reverse view names for the Smarter cli's endpoints in the web console's api.

    Its usage reports' names are in :class:`smarter.apps.api.web.cli.reports.urls.CliReportsApiWebReverseNames`.
    """

    namespace = f"{path_namespace}:{namespace}"


urlpatterns = [
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
]
