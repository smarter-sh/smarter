"""
URL configuration for an LLMClient's A/B test report in the web console's api.

These are mounted at ``/api/web/llmclient/experiments/``, from :mod:`smarter.apps.frontoffice.llmclient.api.web.urls`, and the
LLMClient list's A/B test tab calls them:

- ``report/<llmclient id>/``: how each variant of an experiment compares with the control.
- ``csv/<llmclient id>/``: the CSV of the experiment's sessions or pairs.

See :mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.views`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.api.web.experiments.views import (
    ExperimentCsvView,
    ExperimentReportView,
)
from smarter.apps.frontoffice.llmclient.const import namespace as app_namespace
from smarter.common.utils import to_snake_case

namespace = "experiments"
app_name = namespace


class ExperimentReportApiWebReverseNames:
    """
    Reverse view names for an LLMClient's A/B test report in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{ExperimentReportApiWebReverseNames.namespace}:{ExperimentReportApiWebReverseNames.report}",
            kwargs={"llmclient_id": llmclient.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    report = to_snake_case(ExperimentReportView.__name__)
    csv = to_snake_case(ExperimentCsvView.__name__)


urlpatterns = [
    path("report/<int:llmclient_id>/", ExperimentReportView.as_view(), name=ExperimentReportApiWebReverseNames.report),
    path("csv/<int:llmclient_id>/", ExperimentCsvView.as_view(), name=ExperimentReportApiWebReverseNames.csv),
]
