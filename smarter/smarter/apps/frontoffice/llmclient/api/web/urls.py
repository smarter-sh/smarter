"""
The urls of the LLMClient app in the web console's API, under ``/api/web/llmclient/``.

- ``reports/``: the usage reports of the LLMClients (:mod:`smarter.apps.frontoffice.llmclient.api.web.reports.urls`).
- ``experiments/``: the reports of their A/B tests (:mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.urls`).

The other endpoints of the LLMClient list and detail pages are the prompt app's
(:mod:`smarter.apps.backoffice.prompt.api.web.urls`).

See :doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import include, path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.const import namespace
from smarter.lib.reports.const import namespace as reports_namespace

from .experiments import urls as experiments_web_urls
from .reports import urls as reports_web_urls

app_name = namespace


class LLMClientApiWebReverseNames:
    """
    The namespace of the app's urls in the web console's API.

    The names of the reports' urls are in
    :class:`~smarter.apps.frontoffice.llmclient.api.web.reports.urls.LLMClientReportsApiWebReverseNames` and
    :class:`~smarter.apps.frontoffice.llmclient.api.web.experiments.urls.ExperimentReportApiWebReverseNames`.
    """

    namespace = f"{path_namespace}:{namespace}"


urlpatterns = [
    path(f"{reports_namespace}/", include(reports_web_urls, namespace=reports_namespace)),
    path(
        f"{experiments_web_urls.namespace}/",
        include(experiments_web_urls, namespace=experiments_web_urls.namespace),
    ),
]
