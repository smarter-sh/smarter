"""
Test the Catalog dashboard views: the React list page, its list, clone, delete and rename api, and the manifest page.

See :class:`smarter.lib.unittest.resource_views.ResourceViewsTestMixin`.
"""

from smarter.apps.backoffice.api.web.session.views import flags, sidebar
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.catalog.api.web.urls import CatalogApiWebReverseNames
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of
from smarter.apps.frontoffice.catalog.urls import CatalogReverseNames
from smarter.lib.unittest.resource_views import ResourceViewsTestMixin


class TestCatalogViews(ResourceViewsTestMixin, TestAccountMixin):
    """Test the Catalog dashboard views."""

    model = Catalog
    # pyright reads a ReverseNames class as a value of the ReverseNamesClass protocol, which it
    # can't match against the class's own attributes; mypy matches them.
    reverse_names = CatalogReverseNames  # pyright: ignore[reportAssignmentType]
    web_reverse_names = CatalogApiWebReverseNames  # pyright: ignore[reportAssignmentType]
    id_kwarg = "catalog_id"
    resource_name_prefix = "test_catalog_views"

    @classmethod
    def create_resource(cls, name: str) -> Catalog:
        catalog = catalog_of(name)
        catalog.user_profile = cls.user_profile
        catalog.save()
        return catalog

    def test_web_api_paths(self):
        """Test that the list page's endpoints are in the web console's api."""
        self.assertEqual(self.web_url("listview_all"), "/api/web/catalog/listview/")
        self.assertEqual(self.web_url("listview", ownership_filter="owned"), "/api/web/catalog/listview/owned/")
        self.assertEqual(self.web_id_url("clone", 1, new_name="x"), "/api/web/catalog/clone/1/x/")
        self.assertEqual(self.web_id_url("rename", 1, new_name="x"), "/api/web/catalog/rename/1/x/")
        self.assertEqual(self.web_id_url("delete", 1), "/api/web/catalog/delete/1/")

    def test_list_shows_currency_and_items(self):
        """Test that each row of the list says the Catalog's currency and how many items it has."""
        data = self.post(self.web_url("listview", ownership_filter="owned") + "?invalidate_cache=true&page_size=100")
        rows = [item for item in data["objects"] if item["name"] == self.resource.name]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["currency"], rows[0]["itemCount"]), ("CAD", 2))

    def test_sidebar_links_to_the_list(self):
        """Test that the session gives the console the Catalog list's link, and its flag."""
        console_flags = flags(self.non_admin_user)
        self.assertTrue(console_flags.catalog)
        links = sidebar(self.non_admin_user, console_flags)
        self.assertEqual(links.catalogs, "/catalog/")
