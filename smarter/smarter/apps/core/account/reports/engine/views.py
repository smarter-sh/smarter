"""
The web console's API views of the usage reports: one resource's usage, its history, and the summary of its kind.

These are base classes. An app that reports on its resources subclasses them in its ``api/web/reports/urls.py``, sets
:attr:`~ResourceReportViewBase.report_kind` to its
:class:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind`, and mounts them under its ``reports/``
path.

**What it provides**

- **The summary**, ``GET .../reports/summary/``, from :class:`ResourceSummaryViewBase`: every resource of the kind that
  the user may read, with its usage. The query string is a
  :class:`~smarter.lib.reports.engine.contract.ResourceSummaryQuery`: ``granularity``, ``start`` and ``end``.
- **The usage report**, ``GET .../reports/usage/<id>/``, from :class:`ResourceUsageViewBase`: one resource's usage. The
  query string is a :class:`~smarter.lib.reports.engine.contract.ResourceUsageQuery`: ``granularity`` (``day``,
  ``week``, ``month`` or ``year``), ``start`` and ``end`` (ISO dates), ``user`` (the id of a user profile) and
  ``apiKey`` (a key id, or ``none``).
- **The history**, ``GET .../reports/history/<id>/``, from :class:`ResourceHistoryViewBase`: a page of one resource's
  requests, newest first. The query string is a :class:`~smarter.lib.reports.engine.contract.ResourceHistoryQuery`:
  ``before`` (the previous page's ``nextCursor``), ``limit``, ``user``, ``apiKey`` and ``errorsOnly``.

**How it works**

:meth:`ResourceReportViewBase.respond` handles every request in the same order. It finds the resource, calls the
subclass's ``build()``, and returns the report as JSON, as defined by :mod:`smarter.lib.reports.engine.contract`.

**Permissions and errors**

- The response is ``404`` if the user may not read the resource, as
  :meth:`~smarter.apps.core.account.reports.engine.usage.ResourceReportKind.readable` decides, exactly as for a resource
  that does not exist.
- A user who may read a resource doesn't necessarily see all of its requests.
  :func:`~smarter.apps.core.account.reports.scope.usage_scope` determines which requests a report includes.
- The response is ``400`` for an invalid query.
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
    Return the fields of a request's query string that a report accepts.

    :param request: The request.
    :param names: The names of the fields that the report accepts. Any other field is ignored.
    :returns: The fields that have a value.
    """
    fields: SmarterDictType = {}
    for name in names:
        value = request.GET.get(name)
        if value:
            fields[name] = value
    return fields


def error_response(message: str, status: HTTPStatus) -> JsonResponse:
    """
    Return an error as JSON.

    :param message: The error message.
    :param status: The HTTP status.
    :returns: The response, whose body is ``{"error": message}``.
    """
    return JsonResponse({"error": message}, status=status)


class ResourceReportViewBase(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the report views, which finds the requested resource and handles errors.

    A subclass for a type of report implements :meth:`build`, and calls :meth:`respond` from its ``get()``. This module
    has one for each of the three types. An app then subclasses those, and sets two attributes:

    - :attr:`report_kind`: the kind of resource to report on. Its ``lookup_field`` is the model field by which the URL
      identifies a resource, such as the ``key_id`` of an API key.
    - :attr:`url_kwarg`: the name of the URL's path parameter that contains the value of that field.

    Only a signed-in user may call the views, and their responses are never cached.
    """

    report_kind: ResourceReportKind
    """The kind of resource that the view reports on."""

    url_kwarg: str = "resource_id"
    """The url's path parameter that names the resource, e.g. ``llmclient_id``."""

    def readable_resource(self, user_profile: UserProfile, resource_id: object) -> Optional[Model]:
        """
        Return the resource that the URL identifies, if the user may read it.

        :param user_profile: The user's profile.
        :param resource_id: The value of the URL's :attr:`url_kwarg`.
        :returns: The resource, or None if it does not exist or the user may not read it.
        """
        resources = self.report_kind.readable(user_profile)
        retval = resources.filter(**{self.report_kind.lookup_field: resource_id}).first()
        return retval

    def respond(self, request: HttpRequest, resource_id: object) -> JsonResponse:
        """
        Build the view's report, and convert any error into a response.

        :param request: The request.
        :param resource_id: The value of the URL's :attr:`url_kwarg`, or None for a summary.
        :returns: The report, ``400`` for an invalid query, ``401`` if the user has no profile, or ``404`` if the user
            may not read the resource.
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

        Subclasses must implement this method.

        :param request: The request, whose query string contains the report's query.
        :param user_profile: The user's profile.
        :param resource: The resource, or None for a summary.
        :returns: The report.
        :raises ValidationError: If the query string is invalid.
        :raises UsageQueryError: If the query is valid, but the report cannot be built for it.
        """
        raise NotImplementedError


class ResourceUsageViewBase(ResourceReportViewBase):
    """
    Return the usage report of one resource: ``GET .../reports/usage/<id>/``.

    The report contains the resource's usage in each day, week, month or year of a range, and its breakdowns, such as
    who used the resource and with which API key.
    :func:`~smarter.apps.core.account.reports.engine.usage.build_usage_report` builds it. The user must be able to read
    the resource, and otherwise receives ``404``.
    """

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a resource's usage report.

        :param request: The request, whose query string contains the report's query.
        :param kwargs: The URL's path parameters, which include :attr:`url_kwarg`.
        :returns: The report, ``400`` for an invalid query, or ``404`` if the user may not read the resource.
        """
        return self.respond(request, kwargs[self.url_kwarg])

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """
        Build the resource's usage report.

        :param request: The request, whose query string contains the report's query.
        :param user_profile: The profile of the user who requests the report.
        :param resource: The resource.
        :returns: The report.
        :raises pydantic.ValidationError: If the query is invalid.
        :raises UsageQueryError: If the query is valid, but the report cannot be built for it.
        """
        query = ResourceUsageQuery.model_validate(query_fields(request, USAGE_QUERY_FIELDS))
        report = build_usage_report(self.report_kind, resource, user_profile, query)  # type: ignore[arg-type]
        return report


class ResourceHistoryViewBase(ResourceReportViewBase):
    """
    Return one page of a resource's history: ``GET .../reports/history/<id>/``.

    The page contains the resource's requests, newest first, and the cursor of the next page, which the console sends
    back as ``before``. :func:`~smarter.apps.core.account.reports.engine.usage.build_history_page` builds the page. The
    user must be able to read the resource, and otherwise receives ``404``.
    """

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of a resource's requests, newest first.

        :param request: The request, whose query string contains the page's query.
        :param kwargs: The URL's path parameters, which include :attr:`url_kwarg`.
        :returns: The page, ``400`` for an invalid query, or ``404`` if the user may not read the resource.
        """
        return self.respond(request, kwargs[self.url_kwarg])

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """
        Build a page of the resource's history.

        :param request: The request, whose query string contains the page's query.
        :param user_profile: The profile of the user who requests the page.
        :param resource: The resource.
        :returns: The page.
        :raises pydantic.ValidationError: If the query is invalid.
        :raises UsageQueryError: If the query is valid, but the report cannot be built for it.
        """
        query = ResourceHistoryQuery.model_validate(query_fields(request, HISTORY_QUERY_FIELDS))
        page = build_history_page(self.report_kind, resource, user_profile, query)  # type: ignore[arg-type]
        return page


class ResourceSummaryViewBase(ResourceReportViewBase):
    """
    Return the usage of every resource of a kind that the user may read: ``GET .../reports/summary/``.

    The summary has one row for each resource, including those that were never used, and the time at which each was last
    used. :func:`~smarter.apps.core.account.reports.engine.usage.build_summary` builds it. The URL names no resource, so
    :attr:`url_kwarg` is not used.
    """

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the summary of the kind's resources.

        :param request: The request, whose query string contains the summary's range.
        :returns: The summary, or ``400`` for an invalid query.
        """
        return self.respond(request, None)

    def build(self, request: HttpRequest, user_profile: UserProfile, resource: Optional[Model]) -> BaseModel:
        """
        Build the summary of the kind's resources.

        :param request: The request, whose query string contains the summary's range.
        :param user_profile: The profile of the user who requests the summary. It determines which resources are
            included.
        :param resource: Always None, because the summary covers all resources of the kind.
        :returns: The summary.
        :raises pydantic.ValidationError: If the query is invalid.
        :raises UsageQueryError: If the query is valid, but the report cannot be built for it.
        """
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
