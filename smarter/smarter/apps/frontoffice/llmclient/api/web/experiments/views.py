"""
The web console's api of an LLMClient's A/B test report.

- ``GET /api/web/llmclient/experiments/report/<llmclient id>/``: how each variant of one of the LLMClient's experiments
  compares with the control. Its query string is
  :class:`~smarter.apps.frontoffice.llmclient.api.web.experiments.contract.ExperimentReportQuery`: ``experiment`` (a name, or none
  for the current one), ``start`` and ``end`` (ISO dates, each optional).
- ``GET /api/web/llmclient/experiments/csv/<llmclient id>/``: the CSV of the experiment's sessions or pairs, as a file
  to download. Its query string is the report's.

Anyone who may read the LLMClient may read its report, as its usage reports: see
:func:`~smarter.apps.frontoffice.llmclient.experiment_report.report_llmclient`. Any other LLMClient is a 404.
"""

from http import HTTPStatus

from django.http import HttpRequest, HttpResponse, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    bad_request,
    not_signed_in,
    query_fields,
)
from smarter.apps.frontoffice.llmclient.api.web.experiments.contract import (
    ExperimentReportQuery,
)
from smarter.apps.frontoffice.llmclient.experiment_report import (
    build_report,
    chosen_experiment,
    csv_filename,
    experiment_csv,
    experiment_names,
    report_llmclient,
)
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def llmclient_not_found(llmclient_id: int) -> JsonResponse:
    """The answer to an LLMClient that doesn't exist, or that the user may not read: 404."""
    retval = JsonResponse({"error": f"LLMClient {llmclient_id} not found."}, status=HTTPStatus.NOT_FOUND)
    return retval


class ExperimentReportView(SmarterAuthenticatedNeverCachedWebView):
    """How each variant of an LLMClient's experiment compares with the control, over a range of days."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the report.

        :param request: The request, whose query string is the experiment and the range.
        :param kwargs: ``llmclient_id``, the LLMClient's id.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the LLMClient.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        llmclient_id: int = kwargs["llmclient_id"]
        llmclient = report_llmclient(user_profile, llmclient_id)
        if llmclient is None:
            return llmclient_not_found(llmclient_id)
        try:
            query = ExperimentReportQuery.model_validate(query_fields(request, ExperimentReportQuery))
        except ValidationError as e:
            return bad_request(e)
        report = build_report(llmclient, query)
        logger.debug("report of experiment %s of LLMClient %s", report.experiment, llmclient.pk)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class ExperimentCsvView(SmarterAuthenticatedNeverCachedWebView):
    """The CSV of an LLMClient's experiment, as a file to download."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the CSV of the experiment's sessions, or pairs.

        :param request: The request, whose query string is the experiment and the range.
        :param kwargs: ``llmclient_id``, the LLMClient's id.
        :returns: The CSV as an attachment, 400 for an invalid query, or 404 if the user may not read the LLMClient.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        llmclient_id: int = kwargs["llmclient_id"]
        llmclient = report_llmclient(user_profile, llmclient_id)
        if llmclient is None:
            return llmclient_not_found(llmclient_id)
        try:
            query = ExperimentReportQuery.model_validate(query_fields(request, ExperimentReportQuery))
        except ValidationError as e:
            return bad_request(e)
        text = experiment_csv(llmclient, query)
        experiment = chosen_experiment(query, experiment_names(llmclient))
        response = HttpResponse(text, content_type="text/csv; charset=utf-8", status=HTTPStatus.OK)
        response["Content-Disposition"] = f'attachment; filename="{csv_filename(llmclient, experiment)}"'
        logger.debug("CSV of experiment %s of LLMClient %s", experiment, llmclient.pk)
        return response


__all__ = ["ExperimentCsvView", "ExperimentReportView"]
