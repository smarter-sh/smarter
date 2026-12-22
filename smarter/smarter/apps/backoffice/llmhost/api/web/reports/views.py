"""
The web console's LLMHosts report api.

- ``GET /api/web/llmhost/reports/summary/``: the LLMHosts and LLMHostComputes of the users whom the signed-in user may
  see. Its query string is :class:`~smarter.apps.backoffice.llmhost.api.web.reports.contract.LLMHostsQuery`: ``granularity``,
  ``start`` and ``end`` (ISO dates). The answer is an
  :class:`~smarter.apps.backoffice.llmhost.api.web.reports.contract.LLMHostsReport`.

Whose LLMHosts a user sees is decided by :func:`~smarter.lib.reports.scope.usage_scope`.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    bad_request,
    invalid_range,
    not_signed_in,
    query_fields,
)
from smarter.apps.backoffice.llmhost.api.web.reports.contract import LLMHostsQuery
from smarter.apps.backoffice.llmhost.reports.hosts import build_llmhosts_report
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.reports.periods import MAX_PERIODS, UsageQueryError

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING])

INVALID_RANGE = f"The range must end on or after its start, and have at most {MAX_PERIODS} periods."
"""The answer to a range that can't be reported, whichever rule it breaks.

The message is fixed, rather than the exception's own, so that nothing of an exception ever reaches the response.
"""


class LLMHostsReportView(SmarterAuthenticatedNeverCachedWebView):
    """The LLMHosts report."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the LLMHosts report, as the signed-in user may see it.

        :param request: The request, whose query string is the report's query.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = LLMHostsQuery.model_validate(query_fields(request, LLMHostsQuery))
            report = build_llmhosts_report(user_profile, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("LLMHosts report: a range that can't be reported")
            return invalid_range(INVALID_RANGE)
        logger.debug("LLMHosts report: %s LLMHosts, scope %s", report.totals.llmhosts, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


__all__ = ["INVALID_RANGE", "LLMHostsReportView"]
