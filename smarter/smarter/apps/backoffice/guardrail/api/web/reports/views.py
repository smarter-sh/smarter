"""
The web console's Guardrail reports api.

- ``GET /api/web/guardrail/reports/summary/``: every guardrail that the user may read, and its events over a range of
  days. Its query string is :class:`~smarter.apps.backoffice.guardrail.api.web.reports.contract.GuardrailSummaryQuery`:
  ``start`` and ``end`` (ISO dates).
- ``GET /api/web/guardrail/reports/detail/<guardrail id>/``: one guardrail's events by day or week, with their
  breakdowns. Its query string is :class:`~smarter.apps.backoffice.guardrail.api.web.reports.contract.GuardrailDetailQuery`:
  ``granularity`` (day or week), ``start`` and ``end``.
- ``GET /api/web/guardrail/reports/events/``: a page of events, newest first. Its query string is
  :class:`~smarter.apps.backoffice.guardrail.api.web.reports.contract.GuardrailEventsQuery`: ``guardrail``, ``deletedGuardrail``,
  ``llmclient``, ``proxy``, ``category``, ``disposition``, ``review`` (awaiting or reviewed), ``before`` (the previous
  page's ``nextCursor``) and ``limit``.
- ``POST /api/web/guardrail/reports/events/review/``: mark events as reviewed. Its JSON body is
  :class:`~smarter.apps.backoffice.guardrail.api.web.reports.contract.GuardrailReviewRequest`: ``{"eventIds": [1, 2]}``.

Which events a user sees is decided by :func:`~smarter.apps.backoffice.guardrail.services.visibility.visible_events`, and which
they may review by :func:`~smarter.apps.backoffice.guardrail.services.visibility.reviewable_events`: those of the accounts that
they administer, or all of them for a superuser. Anyone else's review is a 403. An event excerpts a prompt, so nothing of one is
ever logged.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.dashboard.api.web.reports.views import (
    bad_request,
    not_signed_in,
    query_fields,
)
from smarter.apps.backoffice.guardrail.api.web.reports.contract import (
    GuardrailDetailQuery,
    GuardrailEventsQuery,
    GuardrailReviewRequest,
    GuardrailSummaryQuery,
)
from smarter.apps.backoffice.guardrail.reports.events import (
    build_detail,
    build_events_page,
    build_review,
    build_summary,
    detail_guardrail,
)
from smarter.apps.backoffice.guardrail.services.visibility import may_review
from smarter.apps.backoffice.guardrail.tasks import EVENT_RETENTION_DAYS
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.reports.periods import UsageQueryError

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

INVALID_RANGE = f"The range must end on or after its start, and within the last {EVENT_RETENTION_DAYS} days."
"""The answer to a range that can't be reported, whichever rule it breaks.

The message is fixed, rather than the exception's own, so that nothing of an exception ever reaches the response.
"""

REVIEW_FORBIDDEN = "Only an account's administrator may mark its guardrail events as reviewed."
"""The answer to a review by a user who administers no account."""


def invalid_range() -> JsonResponse:
    """The answer to a range that can't be reported: 400, with :data:`INVALID_RANGE`."""
    retval = JsonResponse({"error": INVALID_RANGE}, status=HTTPStatus.BAD_REQUEST)
    return retval


class GuardrailSummaryView(SmarterAuthenticatedNeverCachedWebView):
    """Every guardrail that the user may read, and its events over a range of days."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the summary, as the signed-in user may see it.

        :param request: The request, whose query string is the report's range.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = GuardrailSummaryQuery.model_validate(query_fields(request, GuardrailSummaryQuery))
            report = build_summary(user_profile, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("summary: a range that can't be reported")
            return invalid_range()
        logger.debug("summary of %s guardrails, scope %s", len(report.guardrails), report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class GuardrailDetailView(SmarterAuthenticatedNeverCachedWebView):
    """One guardrail's events over a range of days, with their breakdowns."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a guardrail's detail.

        :param request: The request, whose query string is the report's range and granularity.
        :param kwargs: ``guardrail_id``, the guardrail's id.
        :returns: The report, 400 for an invalid query, or 404 if the user may not report on the guardrail.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        guardrail_id: int = kwargs["guardrail_id"]
        guardrail = detail_guardrail(user_profile, guardrail_id)
        if guardrail is None:
            return JsonResponse({"error": f"Guardrail {guardrail_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = GuardrailDetailQuery.model_validate(query_fields(request, GuardrailDetailQuery))
            report = build_detail(user_profile, guardrail, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("detail of guardrail %s: a range that can't be reported", guardrail.pk)
            return invalid_range()
        logger.debug("detail of guardrail %s, scope %s", guardrail.pk, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class GuardrailReportEventsView(SmarterAuthenticatedNeverCachedWebView):
    """A page of guardrail events, newest first."""

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of the events that the signed-in user may see.

        :param request: The request, whose query string is the filters and the page.
        :returns: The page, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = GuardrailEventsQuery.model_validate(query_fields(request, GuardrailEventsQuery))
        except ValidationError as e:
            return bad_request(e)
        page = build_events_page(user_profile, query)
        logger.debug("%s guardrail events, scope %s", len(page.events), page.scope)
        return JsonResponse(page.to_json(), status=HTTPStatus.OK)


class GuardrailReviewView(SmarterAuthenticatedNeverCachedWebView):
    """Mark guardrail events as reviewed."""

    http_method_names = ["post"]

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Mark events as reviewed by the signed-in user.

        :param request: The request, whose JSON body has the ``eventIds``.
        :returns: How many were marked, 400 for an invalid body, or 403 for a user who administers no account. An
            event that an administrator may not review isn't marked, or reported as such.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        if not may_review(user_profile.user):
            return JsonResponse({"error": REVIEW_FORBIDDEN}, status=HTTPStatus.FORBIDDEN)
        try:
            body = GuardrailReviewRequest.model_validate_json(request.body)
        except ValidationError as e:
            return bad_request(e)
        result = build_review(user_profile, body)
        return JsonResponse(result.to_json(), status=HTTPStatus.OK)


__all__ = [
    "INVALID_RANGE",
    "REVIEW_FORBIDDEN",
    "GuardrailDetailView",
    "GuardrailReportEventsView",
    "GuardrailReviewView",
    "GuardrailSummaryView",
]
