"""
The OpenAPI page, and the redirect from the OpenAPI document's former address.

The OpenAPI document describes every route of the Smarter API. The API itself serves it, at ``/api/v1/openapi.json``
(:mod:`smarter.apps.backoffice.api.v1.contract.views`). The Docs app adds two views:

- :class:`DocsOpenApiView`, the page at ``/docs/openapi/``, on which the web console renders the document with Scalar,
  a viewer for OpenAPI documents that the console includes.
- :class:`DocsOpenApiJsonView`, at ``/docs/openapi.json``, where the document used to be. It redirects to the API, so
  existing links and generated clients continue to work.

Both are public, because the document describes the API and contains no data.
"""

from typing import Optional

from django.views.generic import RedirectView

from smarter.apps.backoffice.api.v1.urls import ApiV1ReverseNames
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.lib.django.shortcuts import reverse


class DocsOpenApiJsonView(RedirectView):
    """
    The former address of the OpenAPI document, which now redirects to the current one: ``GET /docs/openapi.json``.

    Programs request this file. A code generator, for example, reads it to create a client library for the Smarter API.
    One that was configured before the document moved still requests the old address, and continues to work if it
    follows redirects.

    The view answers with a permanent redirect (``301``) to ``/api/v1/openapi.json``, and keeps the request's query
    string. Anyone may call it.
    """

    permanent = True
    query_string = True

    def get_redirect_url(self, *args, **kwargs) -> Optional[str]:
        """
        Return the address of the API's OpenAPI document.

        The path is resolved for each request, rather than declared as the class's ``url``.

        :param args: The URL's positional arguments, of which there are none.
        :param kwargs: The URL's keyword arguments, of which there are none.
        :returns: ``/api/v1/openapi.json``, followed by the request's query string, if it has one.
        """
        self.url = reverse(ApiV1ReverseNames.namespace, ApiV1ReverseNames.openapi_json)
        return super().get_redirect_url(*args, **kwargs)


class DocsOpenApiView(ConsoleAppView):
    """
    The reference of the Smarter API, for developers who call it from their own programs: ``GET /docs/openapi/``.

    The content is the API's OpenAPI document, a machine-readable description of the API's routes, their parameters and
    their responses. The web console renders it as a page with Scalar.

    Anyone may open it without signing in. The view only returns the console's page, and the console then loads
    ``/api/v1/openapi.json``.
    """


__all__ = ["DocsOpenApiJsonView", "DocsOpenApiView"]
