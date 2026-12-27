"""Test the paths of the docs app, :mod:`smarter.apps.core.docs.urls`."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase

DOCS = DocsReverseNames.namespace


class TestDocsUrls(SmarterTestBase):
    """
    Test that the docs app's paths don't change, because pages and programs outside the app link to them.

    For example, the Smarter CLI's help links to ``/docs/manifest/llmclient/``, and ``sitemap.xml`` gives search engines
    the paths of the public pages. A path that changed would break links in versions of the CLI that are already
    installed.

    The tests compare the paths that ``reverse()`` returns with literal ones, and request the pages that redirect or no
    longer exist with Django's test client. The pages themselves are tested in ``test_views``.
    """

    def setUp(self) -> None:
        super().setUp()
        self.client = Client()

    def test_paths(self) -> None:
        """Each page, and the OpenAPI document's former url, has the path that other programs link to."""
        self.assertEqual(reverse(DOCS, DocsReverseNames.example_manifests), "/docs/manifests/")
        self.assertEqual(reverse(DOCS, DocsReverseNames.json_schemas), "/docs/json-schemas/")
        self.assertEqual(reverse(DOCS, DocsReverseNames.openapi), "/docs/openapi/")
        self.assertEqual(reverse(DOCS, DocsReverseNames.openapi_json), "/docs/openapi.json")
        manifest = reverse(f"{DOCS}:{DocsReverseNames.example_manifest}", kwargs={"kind": "llmclient"})
        self.assertEqual(manifest, "/docs/manifest/llmclient/")
        schema = reverse(f"{DOCS}:{DocsReverseNames.json_schema}", kwargs={"kind": "llmclient"})
        self.assertEqual(schema, "/docs/json-schema/llmclient/")

    def test_home_redirects_to_the_example_manifests(self) -> None:
        """``/docs/`` redirects, temporarily, to the example manifests."""
        response = self.client.get("/docs/")
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response["Location"], "/docs/manifests/")

    def test_drf_yasg_pages_are_gone(self) -> None:
        """The Swagger and Redoc pages, which the OpenAPI page replaced, are a 404."""
        for path in ("/docs/swagger/", "/docs/swagger.json", "/docs/swagger.yaml", "/docs/redoc/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND, path)
