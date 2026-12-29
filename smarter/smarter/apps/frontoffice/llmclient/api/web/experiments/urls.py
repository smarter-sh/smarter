"""
The urls of the A/B test reports in the web console's API, under ``/api/web/llmclient/experiments/``.

- ``report/<llmclient_id>/``: the comparison of each variant of an experiment with the control.
- ``csv/<llmclient_id>/``: the CSV of the experiment's sessions or pairs.

The A/B test tab of the web console's LLMClient list calls them. See
:mod:`smarter.apps.frontoffice.llmclient.api.web.experiments.views` and
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.llmclient.const import namespace as app_namespace
from smarter.common.utils import to_snake_case

from .views import (
    ExperimentCsvView,
    ExperimentReportView,
)

namespace = "experiments"
app_name = namespace


class ExperimentReportApiWebReverseNames:
    """
    The names of the urls of this module, for ``reverse()``.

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
