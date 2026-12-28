# pylint: disable=W0613
"""
The Infrastructure Resource list: how the web console shows the ledger of cloud resources to superusers.

The ledger, :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`, describes the platform's cloud
infrastructure and what is billed, which concerns only the platform's operators. The list is read-only, because the
receivers of the infrastructure signals maintain the ledger.

**How it works**

For example, a superuser opens ``/infrastructure/`` and selects "billable only":

1. :class:`InfrastructureResourceListView` serves the page, and the console renders the list.
2. The list sends a POST request to :class:`InfrastructureResourceListApiView`, with the body ``{"status": "active",
   "billableOnly": true, "page": 1}``.
3. :func:`filter_resources` selects the matching rows, and the view returns one page of them.
4. The response also contains the counts of the entire ledger, from :func:`summary`, and the values that the filters
   offer, from :func:`choices`. The filters do not affect either.

A value of the request that is not valid is ignored, or replaced by its default. It does not cause an error.
"""

from http import HTTPStatus
from typing import Any, Optional

from django.contrib.auth.decorators import login_required
from django.core.handlers.asgi import ASGIRequest
from django.core.paginator import Paginator
from django.db.models import Count, Q, QuerySet
from django.http import JsonResponse
from django.utils.decorators import method_decorator

from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.lib import json, logging
from smarter.lib.django.views import SmarterNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from ..models import InfrastructureResource
from ..serializers import InfrastructureResourceSerializer

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

DEFAULT_PAGE_SIZE = 50
"""The resources of a page, unless the list asks for another number."""

MAX_PAGE_SIZE = 500
"""The most resources that a page may have."""


FORBIDDEN = "Only superusers may see the platform's infrastructure resources."


def summary() -> dict[str, int]:
    """
    Count the resources of the entire ledger.

    :returns: Four counts: ``total``, ``active``, ``activeBillable`` (active resources that the provider bills for) and
        ``destroyed``.
    """
    active = Q(status=InfrastructureResource.Status.ACTIVE)
    return InfrastructureResource.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=active),
        activeBillable=Count("id", filter=active & Q(billable=True)),
        destroyed=Count("id", filter=Q(status=InfrastructureResource.Status.DESTROYED)),
    )


def filter_resources(body: SmarterDictType) -> QuerySet[InfrastructureResource]:
    """
    Return the ledger's resources that match the filters of a request, newest first.

    :param body: The body of the request. Every filter is optional, and one with an invalid value is ignored:

        - ``status``: ``active`` or ``destroyed``. Any other value, such as ``all``, selects both.
        - ``billableOnly``: True to select only the resources that the provider bills for.
        - ``provider`` and ``resourceType``: exact values, e.g. ``aws`` and ``kubernetes.node``.
        - ``text``: text that the resource's name, type, id or service must contain, in upper or lower case.
    :returns: The matching resources.
    """
    qs = InfrastructureResource.objects.order_by("-created_at", "-id")
    status = body.get("status")
    if status in InfrastructureResource.Status.values:
        qs = qs.filter(status=status)
    if body.get("billableOnly") is True:
        qs = qs.filter(billable=True)
    for key, field in (("provider", "provider"), ("resourceType", "resource_type")):
        value = body.get(key)
        if isinstance(value, str) and value:
            qs = qs.filter(**{field: value})
    text = body.get("text")
    if isinstance(text, str) and text.strip():
        text = text.strip()
        qs = qs.filter(
            Q(resource_name__icontains=text)
            | Q(resource_type__icontains=text)
            | Q(resource_id__icontains=text)
            | Q(service__icontains=text)
        )
    return qs


def choices() -> dict[str, list[str]]:
    """
    Return the values that the list's filters offer: the providers and resource types in the entire ledger.

    :returns: The distinct values, sorted, as ``providers`` and ``resourceTypes``.
    """

    def distinct(field: str) -> list[str]:
        """
        Return the distinct values of a field of the ledger, sorted.

        :param field: The name of the field.
        :returns: The values.
        """
        return list(InfrastructureResource.objects.order_by(field).values_list(field, flat=True).distinct())

    return {"providers": distinct("provider"), "resourceTypes": distinct("resource_type")}


def positive_int(value: Any, default: int, maximum: Optional[int] = None) -> int:
    """
    Return a number from a request, or a default if the value is not valid.

    :param value: The value in the request, of any type.
    :param default: The number to return if ``value`` is not an integer from 1 to ``maximum``. A boolean is not accepted
        as an integer.
    :param maximum: The largest number accepted, or None for no limit.
    :returns: ``value`` or ``default``. A value above the maximum is replaced by the default, not by the maximum.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return default
    if maximum is not None and value > maximum:
        return default
    return value


class InfrastructureResourceListView(ConsoleAppView):
    """
    The page of the Infrastructure Resource list, ``/infrastructure/``, in the single-page web console (ADR-035).

    The view serves the console, which renders the list of ``@smarter/infrastructure-resource-list`` for a superuser,
    and a "not found" page for anyone else. The page contains no data: the list requests it from
    :class:`InfrastructureResourceListApiView`, which verifies the user again.
    """


@method_decorator(login_required, name="dispatch")
class InfrastructureResourceListApiView(SmarterNeverCachedWebView):
    """
    The endpoint of the Infrastructure Resource list, ``POST /api/web/infrastructure/listview/``.

    It returns one page of the ledger's resources that match the filters, newest first, together with the counts of the
    entire ledger and the values that the filters offer. Only a superuser may call it. Any other signed-in user receives
    403 Forbidden, and an anonymous user is redirected to the login page.

    **Request.** The JSON body is optional. It can contain the filters of :func:`filter_resources`, and ``page``, which
    starts at 1, and ``pageSize``, whose maximum is :data:`MAX_PAGE_SIZE`. A page number after the last page returns the
    last page.

    **Response**::

        {
            "summary": {"total": 12, "active": 9, "activeBillable": 3, "destroyed": 3},
            "objects": [{"id": 12, "provider": "aws", "resourceType": "dns.zone", ...}],
            "pagination": {"page": 1, "pageSize": 50, "numPages": 1, "count": 9},
            "choices": {"providers": ["aws"], "resourceTypes": ["dns.record", "dns.zone"]}
        }
    """

    def post(self, request: ASGIRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of the ledger's resources that match the filters in the JSON body.

        A body that is not a JSON object is treated as empty.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The response that the class documents, or 403 Forbidden if the user is not a superuser.
        """
        if not request.user.is_superuser:  # type: ignore[union-attr]
            return JsonResponse({"error": FORBIDDEN}, status=HTTPStatus.FORBIDDEN)
        try:
            body = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        page_size = positive_int(body.get("pageSize"), DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE)
        paginator = Paginator(filter_resources(body), page_size)
        # get_page() returns the last page for a page past it.
        page = paginator.get_page(positive_int(body.get("page"), 1))
        retval = {
            "summary": summary(),
            "objects": InfrastructureResourceSerializer(page.object_list, many=True).data,
            "pagination": {
                "page": page.number,
                "pageSize": page_size,
                "numPages": paginator.num_pages,
                "count": paginator.count,
            },
            "choices": choices(),
        }
        logger.debug("returning %s resources", len(retval["objects"]))
        return JsonResponse(retval)


__all__ = [
    "InfrastructureResourceListApiView",
    "InfrastructureResourceListView",
    "choices",
    "filter_resources",
    "summary",
]
