"""
The web console's Proxy history api: the History tab of a Proxy's detail.

- ``GET /api/web/proxy/history/<proxy id>/``: a page of the Proxy's requests, newest first, as the signed-in user may
  see them. Its query string is :class:`~smarter.apps.backoffice.proxy.api.web.reports.usage_contract.ProxyHistoryQuery`:
  ``before`` (the previous page's ``nextCursor``), ``limit``, ``user``, ``apiKey`` and ``errorsOnly``. The answer is a
  :class:`~smarter.apps.backoffice.proxy.api.web.reports.usage_contract.ProxyHistoryPage`. See
  :mod:`smarter.apps.backoffice.proxy.reports.history`, which pages with a keyset, so that every page costs the same.

The user must be able to read the Proxy, as for its usage reports.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.proxy.api.web.reports.usage import readable_proxy
from smarter.apps.backoffice.proxy.api.web.reports.usage_contract import (
    ProxyHistoryQuery,
)
from smarter.apps.backoffice.proxy.reports.history import build_history_page
from smarter.apps.backoffice.proxy.reports.usage import ProxyUsageQueryError
from smarter.lib import logging
from smarter.lib.django.views import SmarterAuthenticatedNeverCachedWebView
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

QUERY_FIELDS = ("before", "limit", "user", "apiKey", "errorsOnly")
"""The query string's fields.

Any other is ignored.
"""


def history_query_of(request: HttpRequest) -> ProxyHistoryQuery:
    """
    The page that a request asks for.

    :param request: The request.
    :returns: Its query, validated.
    :raises ValidationError: if a field is invalid, e.g. a limit that is too large.
    """
    fields: SmarterDictType = {}
    for name in QUERY_FIELDS:
        value = request.GET.get(name)
        if value:
            fields[name] = value
    return ProxyHistoryQuery.model_validate(fields)


class ProxyHistoryView(SmarterAuthenticatedNeverCachedWebView):
    """A page of a Proxy's history."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return a page of a Proxy's requests, newest first.

        :param request: The request, whose query string is the page's query.
        :param kwargs: ``proxy_id``, the Proxy's id.
        :returns: The page, 400 for an invalid query, or 404 if the user may not read the Proxy.
        """
        user_profile = self.user_profile
        if user_profile is None:
            return JsonResponse({"error": "Not signed in."}, status=HTTPStatus.UNAUTHORIZED)
        proxy_id: int = kwargs["proxy_id"]
        proxy = readable_proxy(user_profile, proxy_id)
        if proxy is None:
            return JsonResponse({"error": f"Proxy {proxy_id} not found."}, status=HTTPStatus.NOT_FOUND)
        try:
            query = history_query_of(request)
            page = build_history_page(proxy, user_profile, query)
        except ValidationError as e:
            messages = [error["msg"] for error in e.errors()]
            return JsonResponse({"error": "; ".join(messages)}, status=HTTPStatus.BAD_REQUEST)
        except ProxyUsageQueryError as e:
            return JsonResponse({"error": str(e)}, status=HTTPStatus.BAD_REQUEST)
        logger.debug("history of Proxy %s: %s requests, scope %s", proxy.name, len(page.entries), page.scope)
        return JsonResponse(page.to_json(), status=HTTPStatus.OK)


__all__ = ["ProxyHistoryView", "history_query_of"]
