"""
URL configuration for the Interview reports in the web console's api.

These are mounted at ``/api/web/interview/reports/``, from :mod:`smarter.apps.frontoffice.interview.api.web.urls`, and an
Interview's Reports tab calls them:

- ``report/<interview id>/``: what the Interview's runs add up to.
- ``runs/<interview id>/``: a page of its runs, newest first.
- ``csv/<interview id>/``: the CSV of its runs.

See :mod:`smarter.apps.frontoffice.interview.api.web.reports.views`.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from django.urls import path

from smarter.apps.core.platform.api.namespaces import path_namespace
from smarter.apps.frontoffice.interview.api.web.reports.views import (
    InterviewReportView,
    InterviewRunsCsvView,
    InterviewRunsView,
)
from smarter.apps.frontoffice.interview.const import namespace as interview_namespace
from smarter.common.utils import to_snake_case
from smarter.lib.reports.const import namespace

app_name = namespace


class InterviewReportsApiWebReverseNames:
    """
    Reverse view names for the Interview reports in the web console's api.

    Example
    -------
    .. code-block:: python

        from django.urls import reverse

        url = reverse(
            f"{InterviewReportsApiWebReverseNames.namespace}:{InterviewReportsApiWebReverseNames.report}",
            kwargs={"interview_id": interview.pk},
        )
    """

    namespace = f"{path_namespace}:{interview_namespace}:{namespace}"

    report = to_snake_case(InterviewReportView.__name__)
    runs = to_snake_case(InterviewRunsView.__name__)
    csv = to_snake_case(InterviewRunsCsvView.__name__)


urlpatterns = [
    path("report/<int:interview_id>/", InterviewReportView.as_view(), name=InterviewReportsApiWebReverseNames.report),
    path("runs/<int:interview_id>/", InterviewRunsView.as_view(), name=InterviewReportsApiWebReverseNames.runs),
    path("csv/<int:interview_id>/", InterviewRunsCsvView.as_view(), name=InterviewReportsApiWebReverseNames.csv),
]
