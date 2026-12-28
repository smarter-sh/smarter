# pylint: disable=W0613
"""
API view of a resource's detail, for the web console's resource lists.

When a row of a list is chosen, the list opens the resource's detail, whose Manifest, Hierarchy and Dependencies tabs
are fetched here, from the row's ``detailUrl``. See :mod:`smarter.apps.backoffice.console.resource_detail`.
"""

from http import HTTPStatus

from django.http import HttpRequest, JsonResponse

from smarter.apps.backoffice.console.resource_detail import resource_detail
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


class ResourceDetailView(SmarterAuthenticatedNeverCachedWebView):
    """
    Return the detail of a resource that the user may read: its manifest, what it uses, and what uses it.

    The url names the resource's SAM kind and its record locator, or only its record locator, which a manifest page
    of the console asks with: the kind is then the resource's own. A resource that doesn't exist, that the user may
    not read, or that is not of the kind, is a 404.

    Response shape, a dumped :class:`~smarter.apps.backoffice.console.resource_detail.ResourceDetail`:

    .. code-block:: javascript

        {
            "kind": "Guardrail",
            "name": "pii_redaction",
            "recordLocator": "guardrail-rMTAwx",
            "url": "/guardrail/guardrails/rMTAwx/",
            "manifest": "apiVersion: smarter.sh/v1\\nkind: Guardrail\\n...",
            "manifestError": "",
            "tree": {"kind": "Guardrail", "name": "pii_redaction", "children": [...], ...},
            "dependents": [{"kind": "LLMClient", "name": "stackademy", "children": [], ...}]
        }

    **Example usage**::

        GET /api/web/console/resource/Guardrail/guardrail-rMTAwx/
        GET /api/web/console/resource/guardrail-rMTAwx/
    """

    http_method_names = ["get", "post"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the same JSON as a ``POST``, so that the detail can be opened in a browser.

        :param request: The request.
        :param args: Passed to :meth:`post`.
        :param kwargs: The url's ``record_locator`` and ``kind``, passed to :meth:`post`.
        :returns: The detail, or a 404.
        """
        return self.post(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the resource's detail.

        :param request: The request.
        :param kwargs: ``record_locator``, and ``kind`` if the url names it, from the url.
        :returns: The detail, or ``{"error": ...}``, a 404.
        """
        kind = kwargs.get("kind")
        record_locator = kwargs.get("record_locator", "")
        detail = resource_detail(request, kind, record_locator)
        if detail is None:
            return JsonResponse({"error": f"{kind or record_locator} not found."}, status=HTTPStatus.NOT_FOUND)
        logger.debug("detail of %s %s", kind, record_locator)
        return JsonResponse(detail.model_dump(mode="json"), status=HTTPStatus.OK)
