"""
Test the Catalog dashboard views: the React list page, its list, clone, delete and rename api, and the manifest page.

See :class:`smarter.lib.unittest.resource_views.ResourceViewsTestMixin`.
"""

import os

from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.api.web.session.views import flags, sidebar
from smarter.apps.catalog.api.web.urls import CatalogApiWebReverseNames
from smarter.apps.catalog.manifest.models.catalog.model import SAMCatalog
from smarter.apps.catalog.models import Catalog
from smarter.apps.catalog.urls import CatalogReverseNames
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib.unittest.resource_views import ResourceViewsTestMixin

MANIFEST = os.path.join(os.path.dirname(__file__), "..", "manifest", "brokers", "tests", "data", "catalog.yaml")
"""The broker tests' manifest, a pizza shop's menu with two items."""


def catalog_of(name: str) -> Catalog:
    """
    Return an unsaved Catalog with the test manifest's spec, stored as the broker stores it.

    :param name: The Catalog's name.
    :returns: The Catalog, without an owner.
    """
    data = get_readonly_yaml_file(MANIFEST)
    spec = SAMCatalog(**data).spec
    categories = [category.model_dump(mode="json", exclude_unset=True) for category in spec.categories]
    modifier_groups = [group.model_dump(mode="json", exclude_unset=True) for group in spec.modifierGroups]
    items = [item.model_dump(mode="json", exclude_unset=True) for item in spec.items]
    catalog = Catalog(
        name=name,
        currency=spec.currency,
        categories=categories,
        modifier_groups=modifier_groups,
        items=items,
    )
    return catalog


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
