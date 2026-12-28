# pylint: disable=W0613
"""
API view of the dashboard's global search.

The dashboard's search box posts its query here, and shows the resources of every kind that match
it and that the user may read, grouped by list. See :mod:`smarter.apps.backoffice.console.search`.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse

from smarter.apps.backoffice.console.search import GlobalSearchResponse, global_search
from smarter.apps.core.account.models import get_resolved_user
from smarter.apps.core.account.views.base import SmarterAuthenticatedWebView
from smarter.lib import json, logging

logger = logging.getSmarterLogger(__name__)


class GlobalSearchView(SmarterAuthenticatedWebView):
    """
    Search every list of the web console.

    The query is the ``query`` of the json request body, e.g. ``{"query": "tag:production"}``, or the
    ``query`` query parameter of a GET.

    Response shape, a dumped :class:`~smarter.apps.backoffice.console.search.GlobalSearchResponse`:

    .. code-block:: json

        {
            "query": "tag:production",
            "mode": "tag",
            "error": "",
            "count": 3,
            "groups": [
                {
                    "label": "Guardrails",
                    "count": 3,
                    "url": "/guardrail/?tag=production",
                    "results": [{"name": "pii_redaction", "description": "...", "url": "/guardrail/guardrails/rMTAwx/"}]
                }
            ]
        }
    """

    def query_of(self, request: HttpRequest) -> str:
        """
        Return the query of a request.

        :param request: The request.
        :returns: The ``query`` of the JSON body, or if the body has none, that of the query string. It is empty if
            neither has one.
        """
        try:
            body = json.loads(request.body or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = {}
        query = body.get("query") if isinstance(body, dict) else None
        if not isinstance(query, str):
            query = request.GET.get("query", "")
        return query

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the same JSON as a ``POST``, so that the search can be opened in a browser.

        :param request: The request.
        :param args: Passed to :meth:`post`.
        :param kwargs: Passed to :meth:`post`.
        :returns: The resources that match the query.
        """
        return self.post(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the resources that match the query, grouped by list.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: A dumped :class:`~smarter.apps.backoffice.console.search.GlobalSearchResponse`, without results if
            nobody is signed in.
        """
        user = get_resolved_user(request.user)
        query = self.query_of(request)
        if user is None:
            return JsonResponse(GlobalSearchResponse(query=query).model_dump(mode="json"), status=HTTPStatus.OK)
        logger.debug("query=%s user=%s", query, user)
        response = global_search(user, query)
        return JsonResponse(response.model_dump(mode="json"), status=HTTPStatus.OK)
