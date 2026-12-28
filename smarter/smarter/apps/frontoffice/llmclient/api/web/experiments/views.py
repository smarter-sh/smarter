"""
The views of the A/B test reports in the web console's API.

- ``GET /api/web/llmclient/experiments/report/<llmclient_id>/`` returns the comparison of each variant of one of the
  LLMClient's experiments with the control.
- ``GET /api/web/llmclient/experiments/csv/<llmclient_id>/`` returns the CSV of the experiment's sessions or pairs, as a
  download.

Both have the query string of
:class:`~smarter.apps.frontoffice.llmclient.api.web.experiments.contract.ExperimentReportQuery`: ``experiment``, a name,
whose default is the LLMClient's current experiment, and ``start`` and ``end``, optional ISO dates.

Anyone who may read the LLMClient may read its reports
(:func:`~smarter.apps.frontoffice.llmclient.reports.experiment.report_llmclient`). For anyone else, the response is
``404``.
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
from smarter.apps.frontoffice.llmclient.reports.experiment import (
    build_report,
    chosen_experiment,
    csv_filename,
    experiment_csv,
    experiment_names,
    report_llmclient,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .contract import (
    ExperimentReportQuery,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def llmclient_not_found(llmclient_id: int) -> JsonResponse:
    """
    Return the ``404`` response for an LLMClient that doesn't exist, or that the user may not read.

    :param llmclient_id: The id in the url, which the error message contains.
    :returns: The JSON error response.
    """
    retval = JsonResponse({"error": f"LLMClient {llmclient_id} not found."}, status=HTTPStatus.NOT_FOUND)
    return retval


class ExperimentReportView(SmarterAuthenticatedNeverCachedWebView):
    """Return the report of an LLMClient's experiment: how each variant compares with the control in a range of days."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the report as JSON.

        :param request: The request, whose query string selects the experiment and the range of days.
        :param args: The url's positional arguments, of which there are none.
        :param kwargs: The url's keyword arguments: ``llmclient_id``.
        :returns: The report, ``400`` for an invalid query, or ``404`` if the user may not read the LLMClient.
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
    """Return the CSV of the sessions or pairs of an LLMClient's experiment, as a download."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the CSV of the experiment's sessions, for a split test, or pairs, for a side-by-side test.

        :param request: The request, whose query string selects the experiment and the range of days.
        :param args: The url's positional arguments, of which there are none.
        :param kwargs: The url's keyword arguments: ``llmclient_id``.
        :returns: The CSV as an attachment, ``400`` for an invalid query, or ``404`` if the user may not read the
            LLMClient.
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
