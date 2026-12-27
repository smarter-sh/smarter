"""Test the page and the former url of the OpenAPI document, :mod:`smarter.apps.core.docs.views.openapi`."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.backoffice.console.context_processors import sidebar_context
from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.tests.resource_views import assert_console_page


class TestDocsOpenApi(SmarterTestBase):
    """
    Test how a visitor reaches the OpenAPI document, which describes every route of the Smarter API.

    The API serves the document at ``/api/v1/openapi.json``, and the web console renders it as a page at
    ``/docs/openapi/``. The document used to be at ``/docs/openapi.json``, so that url must redirect, because existing
    links and code generators may still use it. The page must open without signing in, and the console's sidebar must
    link to it.

    The requests are made with Django's test client, which isn't signed in. The tests don't read the document itself.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_document_redirects_to_the_api(self):
        """The document's former url redirects permanently to the API's, and keeps the query string."""
        url = reverse(DocsReverseNames.namespace, DocsReverseNames.openapi_json)
        response = self.client.get(url + "?download=1")
        self.assertEqual(response.status_code, HTTPStatus.MOVED_PERMANENTLY)
        self.assertEqual(response["Location"], "/api/v1/openapi.json?download=1")

    def test_page(self):
        """The page is the web console's, and a visitor who isn't signed in can open it."""
        assert_console_page(self, reverse(DocsReverseNames.namespace, DocsReverseNames.openapi))

    def test_sidebar(self):
        """The web console's sidebar links to the page."""
        sidebar_context.invalidate()
        self.assertEqual(
            sidebar_context()["sidebar"]["openapi"], reverse(DocsReverseNames.namespace, DocsReverseNames.openapi)
        )
