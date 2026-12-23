"""
The web console's api views of the resource usage reports: a usage report, a history and a summary.

Each app that reports on its resources subclasses these views in its ``api/web/reports/urls.py``, with its
:class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`, and mounts them under its ``reports/`` path:

- ``GET .../reports/summary/``: every resource of the kind that the user may read, and its usage. Its query string is
  :class:`~smarter.lib.reports.engine.contract.ResourceSummaryQuery`: ``granularity``, ``start`` and ``end``.
- ``GET .../reports/usage/<id>/``: one resource's usage report. Its query string is
  :class:`~smarter.lib.reports.engine.contract.ResourceUsageQuery`: ``granularity`` (day, week, month or year),
  ``start`` and ``end`` (ISO dates), ``user`` (a profile id) and ``apiKey`` (a key id, or ``none``).
- ``GET .../reports/history/<id>/``: a page of one resource's requests, newest first. Its query string is
  :class:`~smarter.lib.reports.engine.contract.ResourceHistoryQuery`: ``before`` (the previous page's ``nextCursor``),
  ``limit``, ``user``, ``apiKey`` and ``errorsOnly``.

The user must be able to read the resource: :meth:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind.readable`. Which of
its requests they see is decided by :func:`~smarter.apps.core.account.reports.scope.usage_scope`. Every answer is JSON of
:mod:`smarter.lib.reports.engine.contract`; an invalid query is a 400, and a resource that the user may not read a 404.
"""

from http import HTTPStatus
from typing import Optional

from django.db.models import Model
from django.http import HttpRequest, JsonResponse
from pydantic import BaseModel, ValidationError

from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging
from smarter.lib.reports.engine.contract import (
    ResourceHistoryQuery,
    ResourceSummaryQuery,
    ResourceUsageQuery,
)
from smarter.lib.reports.periods import UsageQueryError
from smarter.lib.typing import SmarterDictType

from .usage import (
    ResourceReportKind,
    build_history_page,
    build_summary,
    build_usage_report,
)

logger = logging.getSmarterLogger(__name__)

USAGE_QUERY_FIELDS = ("granularity", "start", "end", "user", "apiKey")
"""The usage report's query string fields.

Any other is ignored.
"""

HISTORY_QUERY_FIELDS = ("before", "limit", "user", "apiKey", "errorsOnly")
"""The history's query string fields."""

SUMMARY_QUERY_FIELDS = ("granularity", "start", "end")
"""The summary's query string fields."""


def query_fields(request: HttpRequest, names: tuple[str, ...]) -> SmarterDictType:
    """
    The fields of a request's query string that a report reads.

    :param request: The request.
    :param names: The fields' names.
    :returns: Each field that has a value.
    """
    fields: SmarterDictType = {}
    for name in names:
        value = request.GET.get(name)
        if value:
            fields[name] = value
    return fields


def error_response(message: str, status: HTTPStatus) -> JsonResponse:
    """
    A JSON error.

    :param message: Why.
    :param status: The HTTP status.
    :returns: The response.
    """
    return JsonResponse({"error": message}, status=status)


class ResourceReportViewBase(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of a resource report's view: its kind, and the resource that a request names.

    A subclass sets :attr:`report_kind` and :attr:`url_kwarg`. The kind's ``lookup_field`` is the field that the url
    names a resource by, e.g. an API key's ``key_id``.
    """

    report_kind: ResourceReportKind
    """The kind of resource that the view reports on."""

    url_kwarg: str = "resource_id"
    """The url's path parameter that names the resource, e.g. ``llmclient_id``."""

    def readable_resource(self, user_profile: UserProfile, resource_id: object) -> Optional[Model]:
        """
        A resource that the user may read.

        :param user_profile: The user's profile.
        :param resource_id: The url's :attr:`url_kwarg`.
        :returns: The resource, or None if there is none that the user may read.
        """
        resources = self.report_kind.readable(user_profile)
        retval = resources.filter(**{self.report_kind.lookup_field: resource_id}).first()
        return retval

    def respond(self, request: HttpRequest, resource_id: object) -> JsonResponse:
        """
        Build the view's report, or the error that prevents it.

        :param request: The request.
        :param resource_id: The url's :attr:`url_kwarg`, or None for a summary.
        :returns: The report, or a 400, 401 or 404.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return error_response("Not signed in.", HTTPStatus.UNAUTHORIZED)
        resource: Optional[Model] = None
        if resource_id is not None:
            resource = self.readable_resource(user_profile, resource_id)
            if resource is None:
                return error_response(f"{self.report_kind.kind} {resource_id} not found.", HTTPStatus.NOT_FOUND)
        try:
            report = self.build(request, user_profile, resource)
        except ValidationError as e:
            messages = [error["msg"] for error in e.errors()]
            return error_response("; ".join(messages), HTTPStatus.BAD_REQUEST)
        except UsageQueryError as e:
            return error_response(str(e), HTTPStatus.BAD_REQUEST)
        logger.debug("%s report of %s %s", type(report).__name__, self.report_kind.kind, resource_id)
        return JsonResponse(report.model_dump(mode="json"), status=HTTPStatus.OK)

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """
        Build the view's report.

        :param request: The request, whose query string is the report's query.
        :param user_profile: The user's profile.
        :param resource: The resource, or None for a summary.
        :returns: The report.
        :raises ValidationError: if the query is invalid.
        :raises UsageQueryError: if it can't be answered.
        """
        raise NotImplementedError


class ResourceUsageViewBase(ResourceReportViewBase):
    """One resource's usage report."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a resource's usage report.

        :param request: The request, whose query string is the report's query.
        :param kwargs: :attr:`url_kwarg`, the resource's id, or the kind's ``lookup_field``.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the resource.
        """
        return self.respond(request, kwargs[self.url_kwarg])

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """Build the resource's usage report."""
        query = ResourceUsageQuery.model_validate(query_fields(request, USAGE_QUERY_FIELDS))
        report = build_usage_report(self.report_kind, resource, user_profile, query)  # type: ignore[arg-type]
        return report


class ResourceHistoryViewBase(ResourceReportViewBase):
    """A page of one resource's history."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of a resource's requests, newest first.

        :param request: The request, whose query string is the page's query.
        :param kwargs: :attr:`url_kwarg`, the resource's id, or the kind's ``lookup_field``.
        :returns: The page, 400 for an invalid query, or 404 if the user may not read the resource.
        """
        return self.respond(request, kwargs[self.url_kwarg])

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """Build a page of the resource's history."""
        query = ResourceHistoryQuery.model_validate(query_fields(request, HISTORY_QUERY_FIELDS))
        page = build_history_page(self.report_kind, resource, user_profile, query)  # type: ignore[arg-type]
        return page


class ResourceSummaryViewBase(ResourceReportViewBase):
    """The usage of every resource of a kind that the user may read."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the summary of the kind's resources.

        :param request: The request, whose query string is the summary's range.
        :returns: The summary, or 400 for an invalid query.
        """
        return self.respond(request, None)

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """Build the summary of the kind's resources."""
        query = ResourceSummaryQuery.model_validate(query_fields(request, SUMMARY_QUERY_FIELDS))
        summary = build_summary(self.report_kind, user_profile, query)
        return summary


__all__ = [
    "HISTORY_QUERY_FIELDS",
    "SUMMARY_QUERY_FIELDS",
    "USAGE_QUERY_FIELDS",
    "ResourceHistoryViewBase",
    "ResourceReportViewBase",
    "ResourceSummaryViewBase",
    "ResourceUsageViewBase",
    "query_fields",
]
