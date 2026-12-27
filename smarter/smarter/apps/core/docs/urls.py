"""
The URLs of the Docs app, mounted at ``/docs/``.

The pages describe the kinds of Smarter Application Manifest (SAM) and the Smarter API. The web console renders all of
them (see :mod:`smarter.apps.core.docs.views.views`), and anyone may read them without signing in:

- ``/docs/``: redirects to the example manifests.
- ``/docs/manifests/`` and ``/docs/manifest/<kind>/``: the example manifests, and the example of one kind.
- ``/docs/json-schemas/`` and ``/docs/json-schema/<kind>/``: the JSON Schemas, and the schema of one kind.
- ``/docs/openapi/``: the API's OpenAPI document, rendered as a page.
- ``/docs/openapi.json``: the document's former address, which redirects to ``/api/v1/openapi.json``.

A kind in a URL is not case-sensitive. The Smarter CLI's help links to the pages in lower case, for example
``/docs/manifest/llmclient/``.
"""

from django.shortcuts import redirect
from django.urls import path

from .const import namespace
from .views.openapi import DocsOpenApiJsonView, DocsOpenApiView
from .views.views import (
    DocsExampleManifestsView,
    DocsExampleManifestView,
    DocsJsonSchemasView,
    DocsJsonSchemaView,
)


class DocsReverseNames:
    """
    The names of the documentation pages' URLs, by which other code links to the pages without writing their paths.

    A page such as ``/docs/openapi/`` is linked from several places, among them the documentation menu of the web
    console and ``sitemap.xml``. They look up its URL by one of these names, so the path is defined only in
    ``urlpatterns``, and can change there. The class is a set of constants, and is never instantiated.

    Pass :attr:`namespace` and a name to :func:`~smarter.lib.django.shortcuts.reverse`. The names of the pages about one
    kind, :attr:`example_manifest` and :attr:`json_schema`, also need the ``kind``.

    .. code-block:: python

        reverse(DocsReverseNames.namespace, DocsReverseNames.openapi)  # "/docs/openapi/"
    """

    namespace = namespace
    example_manifests = "example_manifests"
    example_manifest = "example_manifest"
    openapi = "openapi"
    openapi_json = "openapi-json"
    json_schemas = "json_schemas"
    json_schema = "json_schema"


app_name = namespace
urlpatterns = [
    path("", lambda request: redirect(namespace + ":example_manifests", permanent=False), name="docs-home"),
    # the OpenAPI document's page, and its earlier address, which redirects to the api's.
    path("openapi/", DocsOpenApiView.as_view(), name=DocsReverseNames.openapi),
    path("openapi.json", DocsOpenApiJsonView.as_view(), name=DocsReverseNames.openapi_json),
    # the example manifests, and each kind's, e.g. /docs/manifest/llmclient/, which the smarter cli's help links.
    path("manifests/", DocsExampleManifestsView.as_view(), name=DocsReverseNames.example_manifests),
    path("manifest/<str:kind>/", DocsExampleManifestView.as_view(), name=DocsReverseNames.example_manifest),
    # the JSON Schemas, and each kind's, e.g. /docs/json-schema/llmclient/.
    path("json-schemas/", DocsJsonSchemasView.as_view(), name=DocsReverseNames.json_schemas),
    path("json-schema/<str:kind>/", DocsJsonSchemaView.as_view(), name=DocsReverseNames.json_schema),
]
