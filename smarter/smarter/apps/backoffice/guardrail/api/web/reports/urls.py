"""
URL configuration for the Guardrail reports in the web console's api.

These are mounted at ``/api/web/guardrail/reports/``, from :mod:`smarter.apps.backoffice.guardrail.api.web.urls`, and the Reports
page's Guardrails reports call them:

- ``summary/``: every guardrail, and its events.
- ``detail/<guardrail id>/``: one guardrail's events, with their breakdowns.
- ``events/``: a page of events, newest first.
- ``events/review/``: mark events as reviewed.

See :mod:`smarter.apps.backoffice.guardrail.api.web.reports.views`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.backoffice.guardrail.api.web.reports.views import (
    GuardrailDetailView,
    GuardrailReportEventsView,
    GuardrailReviewView,
    GuardrailSummaryView,
)
from smarter.apps.backoffice.guardrail.const import namespace as guardrail_namespace
from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class GuardrailReportsApiWebReverseNames:
    """
    Reverse view names for the Guardrail reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from django.urls import reverse

        url = reverse(
            f"{GuardrailReportsApiWebReverseNames.namespace}:{GuardrailReportsApiWebReverseNames.detail}",
            kwargs={"guardrail_id": guardrail.pk},
        )
    """

    namespace = f"{path_namespace}:{guardrail_namespace}:{namespace}"

    summary = to_snake_case(GuardrailSummaryView.__name__)
    detail = to_snake_case(GuardrailDetailView.__name__)
    events = to_snake_case(GuardrailReportEventsView.__name__)
    review = to_snake_case(GuardrailReviewView.__name__)


urlpatterns = [
    path("summary/", GuardrailSummaryView.as_view(), name=GuardrailReportsApiWebReverseNames.summary),
    path("detail/<int:guardrail_id>/", GuardrailDetailView.as_view(), name=GuardrailReportsApiWebReverseNames.detail),
    path("events/", GuardrailReportEventsView.as_view(), name=GuardrailReportsApiWebReverseNames.events),
    path("events/review/", GuardrailReviewView.as_view(), name=GuardrailReportsApiWebReverseNames.review),
]
