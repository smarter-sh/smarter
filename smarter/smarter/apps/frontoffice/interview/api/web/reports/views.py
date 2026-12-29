"""
The web console's Interview reports api.

- ``GET /api/web/interview/reports/report/<interview id>/``: what the Interview's runs add up to. Its query string is
  :class:`~smarter.apps.frontoffice.interview.api.web.reports.contract.InterviewReportQuery`: ``start`` and ``end`` (ISO
  dates, each optional).
- ``GET /api/web/interview/reports/runs/<interview id>/``: a page of its runs, newest first, each with its record. Its
  query string is :class:`~smarter.apps.frontoffice.interview.api.web.reports.contract.InterviewRunsQuery`: ``start``,
  ``end``, ``before`` (the previous page's ``nextCursor``) and ``limit``.
- ``GET /api/web/interview/reports/csv/<interview id>/``: the CSV of its runs, one row per run and one column per step,
  as a file to download. Its query string is the report's.

Which runs a user sees is decided by :func:`~smarter.apps.frontoffice.interview.reports.scope.report_scope`: every run
for a superuser and for the Interview's owner, and the runs of their own LLMClients for anyone else who may read it. An
Interview that the user may not read is a 404. A run's answers may hold personal data, so nothing of one is ever logged.
"""

from http import HTTPStatus

from django.http import HttpRequest, HttpResponse, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.console.api.web.reports.views import (
    bad_request,
    not_signed_in,
    query_fields,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.frontoffice.interview.reports import (
    build_report,
    build_runs_page,
    csv_filename,
    report_interview,
    runs_csv,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import (
    InterviewReportQuery,
    InterviewRunsQuery,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def interview_not_found(interview_id: int) -> JsonResponse:
    """
    Return the 404 response for an Interview that doesn't exist, or that the user may not read.

    The two cases get the same answer, so that it doesn't reveal which Interviews exist.

    :param interview_id: The id in the request's url.
    :returns: The response, whose ``error`` names the id.
    """
    retval = JsonResponse({"error": f"Interview {interview_id} not found."}, status=HTTPStatus.NOT_FOUND)
    return retval


class InterviewReportView(SmarterAuthenticatedNeverCachedWebView):
    """What an Interview's runs add up to, over a range of days."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the report, as the signed-in user may see it.

        :param request: The request, whose query string is the report's range.
        :param kwargs: ``interview_id``, the Interview's id.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the Interview.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        interview_id: int = kwargs["interview_id"]
        interview = report_interview(user_profile, interview_id)
        if interview is None:
            return interview_not_found(interview_id)
        try:
            query = InterviewReportQuery.model_validate(query_fields(request, InterviewReportQuery))
        except ValidationError as e:
            return bad_request(e)
        report = build_report(user_profile, interview, query)
        logger.debug("report of Interview %s: %s runs, scope %s", interview.pk, report.runs.started, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class InterviewRunsView(SmarterAuthenticatedNeverCachedWebView):
    """A page of an Interview's runs, newest first."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of the runs that the signed-in user sees.

        :param request: The request, whose query string is the range and the page.
        :param kwargs: ``interview_id``, the Interview's id.
        :returns: The page, 400 for an invalid query, or 404 if the user may not read the Interview.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        interview_id: int = kwargs["interview_id"]
        interview = report_interview(user_profile, interview_id)
        if interview is None:
            return interview_not_found(interview_id)
        try:
            query = InterviewRunsQuery.model_validate(query_fields(request, InterviewRunsQuery))
        except ValidationError as e:
            return bad_request(e)
        page = build_runs_page(user_profile, interview, query)
        logger.debug("%s runs of Interview %s, scope %s", len(page.runs), interview.pk, page.scope)
        return JsonResponse(page.to_json(), status=HTTPStatus.OK)


class InterviewRunsCsvView(SmarterAuthenticatedNeverCachedWebView):
    """The CSV of an Interview's runs, as a file to download."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the CSV of the runs that the signed-in user sees.

        :param request: The request, whose query string is the range.
        :param kwargs: ``interview_id``, the Interview's id.
        :returns: The CSV as an attachment, 400 for an invalid query, or 404 if the user may not read the Interview.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        interview_id: int = kwargs["interview_id"]
        interview = report_interview(user_profile, interview_id)
        if interview is None:
            return interview_not_found(interview_id)
        try:
            query = InterviewReportQuery.model_validate(query_fields(request, InterviewReportQuery))
        except ValidationError as e:
            return bad_request(e)
        text = runs_csv(user_profile, interview, query)
        response = HttpResponse(text, content_type="text/csv; charset=utf-8", status=HTTPStatus.OK)
        response["Content-Disposition"] = f'attachment; filename="{csv_filename(interview)}"'
        logger.debug("CSV of Interview %s", interview.pk)
        return response


__all__ = ["InterviewReportView", "InterviewRunsCsvView", "InterviewRunsView"]
