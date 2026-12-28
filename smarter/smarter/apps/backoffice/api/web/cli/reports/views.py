"""
The web console api of the cli's usage reports.

- ``GET /api/web/cli/reports/usage/``: the cli's usage report (:class:`CliUsageView`). Its query string is
  :class:`~smarter.apps.backoffice.api.web.cli.reports.contract.CliUsageQuery`: ``granularity``, ``start``, ``end``,
  ``user``, ``apiKey``, ``command`` and ``thing``.
- ``GET /api/web/cli/reports/history/``: a page of its history (:class:`CliHistoryView`). Its query string is
  :class:`~smarter.apps.backoffice.api.web.cli.reports.contract.CliHistoryQuery`.

Every signed-in user may read them: which commands they see is decided by
:func:`~smarter.apps.core.account.reports.scope.usage_scope`. An invalid query is a 400, with the reason.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ValidationError

from smarter.apps.backoffice.api.reports.history import build_history_page
from smarter.apps.backoffice.api.reports.usage import build_usage_report
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.reports.engine.views import error_response, query_fields
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging
from smarter.lib.reports.periods import UsageQueryError

from .contract import (
    CliHistoryQuery,
    CliUsageQuery,
)

logger = logging.getSmarterLogger(__name__)

USAGE_QUERY_FIELDS = ("granularity", "start", "end", "user", "apiKey", "command", "thing")
"""The usage report's query string fields.

Any other is ignored.
"""

HISTORY_QUERY_FIELDS = (
    "before",
    "limit",
    "user",
    "apiKey",
    "command",
    "thing",
    "resource",
    "errorsOnly",
    "changesOnly",
)
"""The history's query string fields."""


class CliReportViewBase(SmarterAuthenticatedNeverCachedWebView):
    """The base class of the cli reports' views: build the report, or answer the error that prevents it."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the view's report.

        :param request: The request, whose query string is the report's query.
        :returns: The report, 400 for an invalid query, or 401 without a user profile.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return error_response("Not signed in.", HTTPStatus.UNAUTHORIZED)
        try:
            report = self.build(request, user_profile)
        except ValidationError as e:
            messages = [error["msg"] for error in e.errors()]
            return error_response("; ".join(messages), HTTPStatus.BAD_REQUEST)
        except UsageQueryError as e:
            return error_response(str(e), HTTPStatus.BAD_REQUEST)
        logger.debug("%s of user profile %s", type(report).__name__, user_profile.pk)
        return JsonResponse(report.model_dump(mode="json"), status=HTTPStatus.OK)

    def build(self, request: HttpRequest, user_profile: UserProfile) -> BaseModel:
        """
        Build the view's report.

        :param request: The request, whose query string is the report's query.
        :param user_profile: The user's profile.
        :returns: The report.
        :raises ValidationError: if the query is invalid.
        :raises UsageQueryError: if it can't be answered.
        """
        raise NotImplementedError


class CliUsageView(CliReportViewBase):
    """The cli's usage report."""

    def build(self, request: HttpRequest, user_profile: UserProfile) -> BaseModel:
        """
        Build the cli's usage report.

        :param request: The request, whose query string is a
            :class:`~smarter.apps.backoffice.api.web.cli.reports.contract.CliUsageQuery`.
        :param user_profile: The user's profile, which decides the commands that the report counts.
        :returns: The report.
        :raises ValidationError: If the query is invalid.
        :raises UsageQueryError: If the query can't be answered, e.g. its range ends before it starts.
        """
        query = CliUsageQuery.model_validate(query_fields(request, USAGE_QUERY_FIELDS))
        report = build_usage_report(user_profile, query)
        return report


class CliHistoryView(CliReportViewBase):
    """A page of the cli's history."""

    def build(self, request: HttpRequest, user_profile: UserProfile) -> BaseModel:
        """
        Build a page of the cli's history.

        :param request: The request, whose query string is a
            :class:`~smarter.apps.backoffice.api.web.cli.reports.contract.CliHistoryQuery`.
        :param user_profile: The user's profile, which decides the commands that the page lists.
        :returns: The page.
        :raises ValidationError: If the query is invalid.
        :raises UsageQueryError: If the query can't be answered, e.g. its cursor is invalid.
        """
        query = CliHistoryQuery.model_validate(query_fields(request, HISTORY_QUERY_FIELDS))
        page = build_history_page(user_profile, query)
        return page


__all__ = ["HISTORY_QUERY_FIELDS", "USAGE_QUERY_FIELDS", "CliHistoryView", "CliReportViewBase", "CliUsageView"]
