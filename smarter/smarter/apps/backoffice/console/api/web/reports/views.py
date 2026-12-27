"""
The web console's account reports api: the Reports page's Users reports.

- ``GET /api/web/account/reports/users/``: the user list, banded by account. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.AccountUsersQuery`: ``account``, a part of a company name.
  The answer is an :class:`~smarter.apps.core.account.api.web.reports.contract.AccountUsersReport`.
- ``GET /api/web/account/reports/accounts/``: the accounts that the user list's Account filter suggests. Its query
  string is :class:`~smarter.apps.core.account.api.web.reports.contract.AccountChoicesQuery`: ``q``, the text typed so
  far. The answer is an :class:`~smarter.apps.core.account.api.web.reports.contract.AccountChoices`.
- ``GET /api/web/account/reports/user/<user profile id>/``: a user's detail. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.UserDetailQuery`: ``start`` and ``end`` (ISO dates). The
  answer is a :class:`~smarter.apps.core.account.api.web.reports.contract.UserDetailReport`.
- ``GET /api/web/account/reports/account-summary/``: the account summary, one row per account. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.AccountSummaryQuery`: ``month`` (YYYY-MM) and ``account``.
  The answer is an :class:`~smarter.apps.core.account.api.web.reports.contract.AccountSummaryReport`.
- ``GET /api/web/account/reports/account/<account id>/``: an account's detail. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.AccountDetailQuery`: ``start`` and ``end`` (ISO dates).
  The answer is an :class:`~smarter.apps.core.account.api.web.reports.contract.AccountDetailReport`.
- ``GET /api/web/account/reports/class-progress/``: an account as a class, one row per student. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.ClassProgressQuery`: ``account`` (an id),
  ``includeChildren``, ``includeAdministrators``, ``granularity``, ``start`` and ``end``. The answer is a
  :class:`~smarter.apps.core.account.api.web.reports.contract.ClassProgressReport`.
- ``GET /api/web/account/reports/student-progress/<user profile id>/``: one student's progress. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.StudentProgressQuery`: ``granularity``, ``start`` and
  ``end``. The answer is a :class:`~smarter.apps.core.account.api.web.reports.contract.StudentProgressReport`.
- ``GET /api/web/account/reports/budget-history/``: every budget's spending in its last billing periods. It has no query
  string. The answer is a :class:`~smarter.apps.core.account.api.web.reports.contract.BudgetHistoryReport`.
- ``GET /api/web/account/reports/credentials/``: every Secret and Smarter API key, with its last use and expiry. It has
  no query string. The answer is a :class:`~smarter.apps.core.account.api.web.reports.contract.CredentialsReport`.
- ``GET /api/web/account/reports/latency/``: how long requests took. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.LatencyQuery`: ``kind`` (prompts or commands),
  ``granularity``, ``start`` and ``end``. The answer is a
  :class:`~smarter.apps.core.account.api.web.reports.contract.LatencyReport`.
- ``GET /api/web/account/reports/errors/``: the requests that failed, counted. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.ErrorsQuery`, and the answer an
  :class:`~smarter.apps.core.account.api.web.reports.contract.ErrorsReport`.
- ``GET /api/web/account/reports/failed-requests/``: a page of those requests, the newest first. Its query string is
  :class:`~smarter.apps.core.account.api.web.reports.contract.FailedRequestsQuery`, and the answer a
  :class:`~smarter.apps.core.account.api.web.reports.contract.FailedRequestsPage`.

Whom a user sees is decided by :func:`~smarter.apps.core.account.reports.scope.usage_scope`: everyone, for a superuser;
their account's users, for its administrator; else only themselves. A user whom they may not see is not found. The
account summary has no accounts, and no account is found, for anyone but a superuser or an account's administrator. A
budget is seen by those who see it in the console's list of budgets
(:func:`~smarter.apps.core.account.models.budget.is_visible`).
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ValidationError

from smarter.apps.backoffice.console.reports.accounts import (
    build_account_detail,
    build_account_summary,
    detail_account,
)
from smarter.apps.backoffice.console.reports.errors import (
    build_errors_report,
    build_failed_requests_page,
)
from smarter.apps.backoffice.console.reports.latency import build_latency_report
from smarter.apps.backoffice.console.reports.progress import (
    build_class_progress,
    build_student_progress,
    class_account,
)
from smarter.apps.core.account.api.web.reports.contract import (
    AccountChoicesQuery,
    AccountDetailQuery,
    AccountSummaryQuery,
    AccountUsersQuery,
    ClassProgressQuery,
    ErrorsQuery,
    FailedRequestsQuery,
    LatencyQuery,
    StudentProgressQuery,
    UserDetailQuery,
)
from smarter.apps.core.account.reports.budgets import build_budget_history
from smarter.apps.core.account.reports.users import (
    build_account_choices,
    build_user_detail,
    build_users_report,
    detail_profile,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.core.drf.reports.credentials import build_credentials_report
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.reports.periods import MAX_PERIODS, UsageQueryError
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

INVALID_RANGE = f"The range must end on or after its start, and have at most {MAX_PERIODS} months."
"""The answer to a detail's range that can't be reported, whichever rule it breaks.

The message is fixed, rather than the exception's own, so that nothing of an exception ever reaches the response.
"""

INVALID_PROGRESS_RANGE = f"The range must end on or after its start, and have at most {MAX_PERIODS} days or weeks."
"""The answer to a progress report's range that can't be reported.

Fixed, as :data:`INVALID_RANGE` is.
"""

INVALID_PERIODS_RANGE = f"The range must end on or after its start, and have at most {MAX_PERIODS} periods."
"""The answer to a latency or errors report's range that can't be reported.

Fixed, as :data:`INVALID_RANGE` is.
"""

INVALID_FAILED_REQUESTS_QUERY = (
    f"The range must end on or after its start, and have at most {MAX_PERIODS} days, and before must be the "
    "nextCursor of a page."
)
"""The answer to a page of the failed requests that can't be found, for its range or its cursor.

Fixed, as :data:`INVALID_RANGE` is.
"""


def query_fields(request: HttpRequest, query_model: type[BaseModel]) -> SmarterDictType:
    """
    Return the fields of a request's query string that a query model has, by their aliases.

    :param request: The request.
    :param query_model: The query's model, e.g. :class:`AccountUsersQuery`.
    :returns: Each of the model's fields that the query string has, and isn't empty. Any other is ignored.
    """
    retval: SmarterDictType = {}
    for name, field in query_model.model_fields.items():
        alias = field.alias or name
        value = request.GET.get(alias)
        if value:
            retval[alias] = value
    return retval


def bad_request(error: ValidationError) -> JsonResponse:
    """
    Return the answer to an invalid query.

    :param error: What was invalid.
    :returns: A 400, with the messages.
    """
    messages = [detail["msg"] for detail in error.errors()]
    retval = JsonResponse({"error": "; ".join(messages)}, status=HTTPStatus.BAD_REQUEST)
    return retval


def invalid_range(message: str = INVALID_RANGE) -> JsonResponse:
    """
    Return the answer to a range that can't be reported.

    :param message: What a range must be, a fixed message.
    :returns: A 400, with the message.
    """
    retval = JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
    return retval


def not_signed_in() -> JsonResponse:
    """
    Return the answer to a request without a user profile.

    :returns: A 401, with the message.
    """
    retval = JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
    return retval


class AccountUsersView(SmarterAuthenticatedNeverCachedWebView):
    """The user list, banded by account."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the user list, as the signed-in user may see it.

        :param request: The request, whose query string is the report's query.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = AccountUsersQuery.model_validate(query_fields(request, AccountUsersQuery))
        except ValidationError as e:
            return bad_request(e)
        report = build_users_report(user_profile, query)
        logger.debug("user list: %s users in %s accounts, scope %s", report.users, len(report.accounts), report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class AccountChoicesView(SmarterAuthenticatedNeverCachedWebView):
    """The accounts that the user list's Account filter suggests."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the accounts whose company name contains the text that the user typed.

        :param request: The request, whose ``q`` is the text.
        :returns: The accounts, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = AccountChoicesQuery.model_validate(query_fields(request, AccountChoicesQuery))
        except ValidationError as e:
            return bad_request(e)
        choices = build_account_choices(user_profile, query)
        return JsonResponse(choices.to_json(), status=HTTPStatus.OK)


class UserDetailView(SmarterAuthenticatedNeverCachedWebView):
    """A user's detail: their usage by month, and the resources that they own."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a user's detail.

        :param request: The request, whose query string is the report's range.
        :param kwargs: ``user_profile_id``, the user's profile id.
        :returns: The report, 400 for an invalid query, or 404 if the signed-in user may not see the user.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        user_profile_id: int = kwargs["user_profile_id"]
        profile = detail_profile(user_profile, user_profile_id)
        if profile is None:
            return JsonResponse({"error": f"User {user_profile_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = UserDetailQuery.model_validate(query_fields(request, UserDetailQuery))
            report = build_user_detail(user_profile, profile, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("detail of user profile %s: a range that can't be reported", profile.pk)
            return invalid_range()
        logger.debug("detail of user profile %s, scope %s", profile.pk, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class AccountSummaryView(SmarterAuthenticatedNeverCachedWebView):
    """The account summary: one row per account, with its usage in one month."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the account summary, as the signed-in user may see it.

        :param request: The request, whose query string is the month and the Account filter.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = AccountSummaryQuery.model_validate(query_fields(request, AccountSummaryQuery))
        except ValidationError as e:
            return bad_request(e)
        report = build_account_summary(user_profile, query)
        logger.debug("account summary of %s: %s accounts, scope %s", report.month, len(report.accounts), report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class AccountDetailView(SmarterAuthenticatedNeverCachedWebView):
    """An account's detail: its attributes, users, resources, recent activity and usage by month."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return an account's detail.

        :param request: The request, whose query string is the report's range.
        :param kwargs: ``account_id``, the account's id.
        :returns: The report, 400 for an invalid query, or 404 if the signed-in user may not see the account.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        account_id: int = kwargs["account_id"]
        account = detail_account(user_profile, account_id)
        if account is None:
            return JsonResponse({"error": f"Account {account_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = AccountDetailQuery.model_validate(query_fields(request, AccountDetailQuery))
            report = build_account_detail(user_profile, account, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("detail of account %s: a range that can't be reported", account.pk)
            return invalid_range()
        logger.debug("detail of account %s, scope %s", account.pk, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class ClassProgressView(SmarterAuthenticatedNeverCachedWebView):
    """An account as a class: one row per student, with whether they have started and what they did."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a class's progress, as the signed-in user may see it.

        :param request: The request, whose query string is the report's query.
        :returns: The report, 400 for an invalid query, or 404 if the user may not see the account.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = ClassProgressQuery.model_validate(query_fields(request, ClassProgressQuery))
        except ValidationError as e:
            return bad_request(e)
        account = class_account(user_profile, query.account)
        if account is None:
            return JsonResponse({"error": f"Account {query.account} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            report = build_class_progress(user_profile, account, query)
        except UsageQueryError:
            logger.debug("class progress of account %s: a range that can't be reported", account.pk)
            return invalid_range(INVALID_PROGRESS_RANGE)
        logger.debug(
            "class progress of account %s: %s students, scope %s", account.pk, report.totals.students, report.scope
        )
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class StudentProgressView(SmarterAuthenticatedNeverCachedWebView):
    """One student's progress: their activity, milestones, failed requests and resources."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a student's progress.

        :param request: The request, whose query string is the report's query.
        :param kwargs: ``user_profile_id``, the student's profile id.
        :returns: The report, 400 for an invalid query, or 404 if the signed-in user may not see the student.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        user_profile_id: int = kwargs["user_profile_id"]
        profile = detail_profile(user_profile, user_profile_id)
        if profile is None:
            return JsonResponse({"error": f"User {user_profile_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = StudentProgressQuery.model_validate(query_fields(request, StudentProgressQuery))
            report = build_student_progress(user_profile, profile, query)
        except ValidationError as e:
            return bad_request(e)
        except UsageQueryError:
            logger.debug("progress of user profile %s: a range that can't be reported", profile.pk)
            return invalid_range(INVALID_PROGRESS_RANGE)
        logger.debug("progress of user profile %s, scope %s", profile.pk, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class BudgetHistoryView(SmarterAuthenticatedNeverCachedWebView):
    """Every budget's spending in its last billing periods."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the history of the budgets that the signed-in user may see.

        :param request: The request.
        :returns: The report.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        report = build_budget_history(user_profile)
        logger.debug("budget history: %s attached budgets, scope %s", report.totals.attached, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class CredentialsView(SmarterAuthenticatedNeverCachedWebView):
    """Every Secret and Smarter API key, with its last use and expiry, never its value."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the credentials of the users whom the signed-in user may see.

        :param request: The request.
        :returns: The report.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        report = build_credentials_report(user_profile)
        logger.debug("credentials report: %s credentials, scope %s", len(report.credentials), report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class LatencyView(SmarterAuthenticatedNeverCachedWebView):
    """How long requests took, by period, resource, command and LLM, and the slowest of them."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return how long the requests that the signed-in user may see took.

        :param request: The request, whose query string is the report's query.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = LatencyQuery.model_validate(query_fields(request, LatencyQuery))
        except ValidationError as e:
            return bad_request(e)
        try:
            report = build_latency_report(user_profile, query)
        except UsageQueryError:
            logger.debug("latency report: a range that can't be reported")
            return invalid_range(INVALID_PERIODS_RANGE)
        logger.debug("latency report: %s %s, scope %s", report.totals.requests, report.kind, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class ErrorsView(SmarterAuthenticatedNeverCachedWebView):
    """The requests that failed, by period, command, user and account."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return how many of the requests that the signed-in user may see failed.

        :param request: The request, whose query string is the report's query.
        :returns: The report, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = ErrorsQuery.model_validate(query_fields(request, ErrorsQuery))
        except ValidationError as e:
            return bad_request(e)
        try:
            report = build_errors_report(user_profile, query)
        except UsageQueryError:
            logger.debug("errors report: a range that can't be reported")
            return invalid_range(INVALID_PERIODS_RANGE)
        logger.debug("errors report: %s errors, scope %s", report.totals.errors, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


class FailedRequestsView(SmarterAuthenticatedNeverCachedWebView):
    """The requests that failed, one by one, and why."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of the failed requests that the signed-in user may see, the newest first.

        :param request: The request, whose query string is the page's query.
        :returns: The page, or 400 for an invalid query.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return not_signed_in()
        try:
            query = FailedRequestsQuery.model_validate(query_fields(request, FailedRequestsQuery))
        except ValidationError as e:
            return bad_request(e)
        try:
            page = build_failed_requests_page(user_profile, query)
        except UsageQueryError:
            logger.debug("failed requests: a range or a cursor that can't be reported")
            return invalid_range(INVALID_FAILED_REQUESTS_QUERY)
        logger.debug("failed requests: a page of %s, scope %s", len(page.requests), page.scope)
        return JsonResponse(page.to_json(), status=HTTPStatus.OK)


__all__ = [
    "AccountChoicesView",
    "AccountDetailView",
    "AccountSummaryView",
    "AccountUsersView",
    "BudgetHistoryView",
    "ClassProgressView",
    "CredentialsView",
    "ErrorsView",
    "FailedRequestsView",
    "LatencyView",
    "StudentProgressView",
    "UserDetailView",
    "INVALID_FAILED_REQUESTS_QUERY",
    "INVALID_PERIODS_RANGE",
    "INVALID_PROGRESS_RANGE",
    "INVALID_RANGE",
    "bad_request",
    "invalid_range",
    "not_signed_in",
    "query_fields",
]
