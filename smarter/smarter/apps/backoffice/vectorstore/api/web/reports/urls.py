"""
URL configuration for the usage reports of a Vectorstore in the web console's api.

These are mounted at ``/api/web/vectorstore/reports/``. See :mod:`smarter.lib.reports.engine.views` for their query strings and answers.

- ``summary/``: the usage of every one of the Vectorstores that the user may read.
- ``usage/<vectorstore_id>/``: the usage report of a Vectorstore.
- ``history/<vectorstore_id>/``: a page of its requests, newest first.

These reports are read on demand; none is part of a scheduled distribution.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.vectorstore.api.web.reports.views import (
    VectorstoreHistoryView,
    VectorstoreSummaryView,
    VectorstoreUsageView,
)
from smarter.apps.backoffice.vectorstore.const import namespace as app_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class VectorstoreReportsApiWebReverseNames:
    """
    Reverse view names for the usage reports of a Vectorstore in the web console's api.

    Example
    -------
    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        url = reverse(
            f"{VectorstoreReportsApiWebReverseNames.namespace}:{VectorstoreReportsApiWebReverseNames.usage}",
            kwargs={"vectorstore_id": resource.pk},
        )
    """

    namespace = f"{path_namespace}:{app_namespace}:{namespace}"

    summary = to_snake_case(VectorstoreSummaryView.__name__)
    usage = to_snake_case(VectorstoreUsageView.__name__)
    history = to_snake_case(VectorstoreHistoryView.__name__)


urlpatterns = [
    path("summary/", VectorstoreSummaryView.as_view(), name=VectorstoreReportsApiWebReverseNames.summary),
    path(
        "usage/<int:vectorstore_id>/", VectorstoreUsageView.as_view(), name=VectorstoreReportsApiWebReverseNames.usage
    ),
    path(
        "history/<int:vectorstore_id>/",
        VectorstoreHistoryView.as_view(),
        name=VectorstoreReportsApiWebReverseNames.history,
    ),
]
