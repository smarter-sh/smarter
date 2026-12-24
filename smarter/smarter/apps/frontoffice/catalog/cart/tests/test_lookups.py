"""Test the cart's lookups in a Catalog's spec: the spec of a stored Catalog, and its items, groups and options."""

from smarter.apps.frontoffice.catalog.cart.lookups import (
    groups_by_id,
    items_by_id,
    option_list,
    option_named,
    spec_of,
)
from smarter.apps.frontoffice.catalog.tests.helpers import catalog_of, manifest_spec
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestLookups(SmarterTestBase):
    """Test the lookups of the cart package."""

    def test_spec_of_a_stored_catalog(self):
        """A Catalog's row gives back the spec of the manifest that it was applied from."""
        spec = spec_of(catalog_of("test_lookups"))
        self.assertEqual(spec, manifest_spec())

    def test_items_and_groups_by_id(self):
        spec = manifest_spec()
        self.assertEqual(list(items_by_id(spec)), ["margherita", "cola"])
        self.assertEqual(list(groups_by_id(spec)), ["size", "toppings"])

    def test_option_named(self):
        toppings = groups_by_id(manifest_spec())["toppings"]
        option = option_named(toppings, "pepperoni")
        assert option is not None
        self.assertEqual(option.name, "Pepperoni")
        self.assertIsNone(option_named(toppings, "anchovies"))

    def test_option_list_names_only_what_is_available(self):
        """Olives aren't available today, so the list that an error message gives leaves them out."""
        toppings = groups_by_id(manifest_spec())["toppings"]
        self.assertEqual(option_list(toppings), "mushrooms, pepperoni")
