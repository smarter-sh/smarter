"""
The web console's Proxy usage api: the reports of a Proxy's Usage tab.

- ``GET /api/web/proxy/usage/<proxy id>/``: the Proxy's usage report, as the signed-in user may see it. Its query
  string is :class:`~smarter.apps.backoffice.proxy.api.web.reports.usage_contract.ProxyUsageQuery`: ``granularity`` (day, week,
  month or year), ``start`` and ``end`` (ISO dates), ``user`` (a profile id) and ``apiKey`` (a key id, or
  ``none``). The answer is a :class:`~smarter.apps.backoffice.proxy.api.web.reports.usage_contract.ProxyUsageReport`.

The user must be able to read the Proxy. Which of its requests they see is decided by
:func:`~smarter.apps.backoffice.proxy.reports.usage.usage_scope`: their own, their account's, or, for a superuser, everyone's.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import ProxyUsageQuery
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.reports.usage import (
    ProxyUsageQueryError,
    build_report,
)
from smarter.apps.backoffice.proxy.services import proxies_for
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

QUERY_FIELDS = ("granularity", "start", "end", "user", "apiKey")
"""The query string's fields.

Any other is ignored.
"""


def query_of(request: HttpRequest) -> ProxyUsageQuery:
    """
    The report that a request asks for.

    :param request: The request.
    :returns: Its query, validated.
    :raises ValidationError: if a field is invalid, e.g. an unknown granularity or a malformed date.
    """
    fields: SmarterDictType = {}
    for name in QUERY_FIELDS:
        value = request.GET.get(name)
        if value:
            fields[name] = value
    return ProxyUsageQuery.model_validate(fields)


def readable_proxy(user_profile: UserProfile, proxy_id: int) -> Optional[Proxy]:
    """
    A Proxy that a user may read, for its reports: any Proxy for a superuser, else one of :func:`proxies_for`.

    :param user_profile: The user's profile.
    :param proxy_id: The Proxy's id.
    :returns: The Proxy, or None if there is none that they may read.
    """
    if user_profile.user.is_superuser:
        proxies = Proxy.objects.all()
    else:
        proxies = proxies_for(user_profile)
    return proxies.filter(pk=proxy_id).first()


class ProxyUsageView(SmarterAuthenticatedNeverCachedWebView):
    """A Proxy's usage report."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a Proxy's usage report.

        :param request: The request, whose query string is the report's query.
        :param kwargs: ``proxy_id``, the Proxy's id.
        :returns: The report, 400 for an invalid query, or 404 if the user may not read the Proxy.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        proxy_id: int = kwargs["proxy_id"]
        proxy = readable_proxy(user_profile, proxy_id)
        if proxy is None:
            return JsonResponse({"error": f"Proxy {proxy_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = query_of(request)
            report = build_report(proxy, user_profile, query)
        except ValidationError as e:
            messages = [error["msg"] for error in e.errors()]
            return JsonResponse({"error": "; ".join(messages)}, status=HTTPStatus.BAD_REQUEST)
        except ProxyUsageQueryError as e:
            return JsonResponse({"error": str(e)}, status=HTTPStatus.BAD_REQUEST)
        logger.debug("usage of Proxy %s, %s, scope %s", proxy.name, query.granularity, report.scope)
        return JsonResponse(report.to_json(), status=HTTPStatus.OK)


__all__ = ["ProxyUsageView", "query_of", "readable_proxy"]
