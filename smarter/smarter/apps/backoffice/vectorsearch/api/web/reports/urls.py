"""
URL configuration of the usage reports of Vectorsearches, in the web console's api.

The urls are mounted at ``/api/web/vectorsearch/reports/``:

- ``summary/``: the usage of every Vectorsearch that the user may read.
- ``usage/<vectorsearch_id>/``: the usage report of a Vectorsearch.
- ``history/<vectorsearch_id>/``: a page of its requests, newest first.

:mod:`smarter.apps.core.account.reports.engine.views` describes their query strings and responses. The reports are read
on demand, and none is part of a scheduled distribution.
"""

from django.urls import path

from smarter.apps.backoffice.vectorsearch.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

from .views import (
    VectorsearchHistoryView,
    VectorsearchSummaryView,
    VectorsearchUsageView,
)

app_name = namespace


class VectorsearchReportsApiWebReverseNames:
    """
    The url names of the usage reports of Vectorsearches, in the web console's api.

    .. code-block:: python

        from django.urls import reverse

        names = VectorsearchReportsApiWebReverseNames
        url = reverse(f"{names.namespace}:{names.usage}", kwargs={"vectorsearch_id": vectorsearch.pk})
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"
    """The full namespace of the reports' urls."""

    summary = to_snake_case(VectorsearchSummaryView.__name__)
    """The usage of every Vectorsearch that the user may read."""

    usage = to_snake_case(VectorsearchUsageView.__name__)
    """The usage report of a Vectorsearch."""

    history = to_snake_case(VectorsearchHistoryView.__name__)
    """A page of a Vectorsearch's requests."""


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
