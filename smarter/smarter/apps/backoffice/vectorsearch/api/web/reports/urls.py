"""
URL configuration for the usage reports of a Vectorsearch in the web console's api.

These are mounted at ``/api/web/vectorsearch/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the Vectorsearches that the user may read.
- ``usage/<vectorsearch_id>/``: the usage report of a Vectorsearch.
- ``history/<vectorsearch_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.vectorsearch.api.web.reports.views import (
    VectorsearchHistoryView,
    VectorsearchSummaryView,
    VectorsearchUsageView,
)
from smarter.apps.backoffice.vectorsearch.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class VectorsearchReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of a Vectorsearch in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{VectorsearchReportsApiWebReverseNames.namespace}:{VectorsearchReportsApiWebReverseNames.usage}",
            kwargs={"vectorsearch_id": resource.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(VectorsearchSummaryView.__name__)
    usage = to_snake_case(VectorsearchUsageView.__name__)
    history = to_snake_case(VectorsearchHistoryView.__name__)


urlpatterns = [
    path("summary/", VectorsearchSummaryView.as_view(), name=VectorsearchReportsApiWebReverseNames.summary),
    path(
        "usage/<int:vectorsearch_id>/",
        VectorsearchUsageView.as_view(),
        name=VectorsearchReportsApiWebReverseNames.usage,
    ),
    path(
        "history/<int:vectorsearch_id>/",
        VectorsearchHistoryView.as_view(),
        name=VectorsearchReportsApiWebReverseNames.history,
    ),
]
