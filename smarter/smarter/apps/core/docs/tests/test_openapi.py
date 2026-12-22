"""Test the OpenAPI contract's views in the docs app: :mod:`smarter.apps.core.docs.views.openapi`."""

from http import HTTPStatus

from django.test import Client

from smarter.apps.backoffice.dashboard.context_processors import sidebar_context
from smarter.apps.core.docs.urls import DocsReverseNames
from smarter.lib.django.shortcuts import reverse
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.resource_views import assert_console_page


class TestDocsOpenApi(SmarterTestBase):
    """Test the OpenAPI document's earlier url, its page, and the sidebar's link to the page."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_document_redirects_to_the_api(self):
        """The document's earlier url redirects, permanently and with its query string, to the api's."""
        url = reverse(DocsReverseNames.namespace, DocsReverseNames.openapi_json)
        response = self.client.get(url + "?download=1")
        self.assertEqual(response.status_code, HTTPStatus.MOVED_PERMANENTLY)
        self.assertEqual(response["Location"], "/api/v1/openapi.json?download=1")

    def test_page(self):
        """The page is the console's, for anyone: the console renders the document with Scalar."""
        assert_console_page(self, reverse(DocsReverseNames.namespace, DocsReverseNames.openapi))

    def test_sidebar(self):
        """The web console's sidebar links to the page."""
        sidebar_context.invalidate()
        self.assertEqual(
            sidebar_context()["sidebar"]["openapi"], reverse(DocsReverseNames.namespace, DocsReverseNames.openapi)
        )
