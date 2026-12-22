"""
URL configuration for the LLMClient app's endpoints in the web console's api.

These are mounted at ``/api/web/llmclient/``. An LLMClient's usage reports are under ``reports/``:
:mod:`smarter.apps.frontoffice.llmclient.api.web.reports.urls`, and its A/B test report under ``experiments/``:
:mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.urls`. The LLMClient list page's own endpoints are the prompt app's,
:mod:`smarter.apps.backoffice.prompt.api.web.urls`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.api.web.experiments import (
    urls as experiments_web_urls,
)
from smarter.apps.frontoffice.llmclient.api.web.reports import urls as reports_web_urls
from smarter.apps.frontoffice.llmclient.const import namespace
from smarter.lib.reports.const import namespace as reports_namespace

app_name = namespace


class LLMClientApiWebReverseNames:
    """
    Reverse view names for the LLMClient app's endpoints in the web console's api.

    Its usage reports' names are in
    :class:`smarter.apps.frontoffice.llmclient.api.web.reports.urls.LLMClientReportsApiWebReverseNames`.
    """

    namespace = f"{path_namespace}:{namespace}"


urlpatterns = [
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
    path(
        f"{experiments_web_urls.namespace}/",
        include(experiments_web_urls, namespace=experiments_web_urls.namespace),
    ),
]
