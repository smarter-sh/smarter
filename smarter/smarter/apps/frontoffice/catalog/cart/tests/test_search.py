"""Test the search of a Catalog's items, which the cart's find_items tool runs."""

from unittest.mock import patch

from smarter.apps.frontoffice.catalog.cart.models import CartItemSearch
from smarter.apps.frontoffice.catalog.cart.search import find_items
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestFindItems(SmarterTestBase):
    """Test :func:`smarter.apps.frontoffice.catalog.cart.search.find_items`."""

    def found(self, query: str = "", category: str = "") -> list[str]:
        """Return the ids of the items that a search finds."""
        found = find_items(manifest_spec(), CartItemSearch(query=query, category=category))
        ids = [item.id for item in found.items]
        return ids

    def test_words_match_names_descriptions_tags_and_categories(self):
        """Every word must match something: a name, a description, a tag, or a category's id or name."""
        for query, ids in (
            ("", ["margherita", "cola"]),
            ("Cola", ["cola"]),
            ("mozzarella", ["margherita"]),
            ("vegetarian", ["margherita"]),
            ("pizza", ["margherita"]),
            ("drinks", ["cola"]),
            ("vegetarian cola", []),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.found(query), ids)

    def test_a_category(self):
        self.assertEqual(self.found(category="drinks"), ["cola"])
        self.assertEqual(self.found("cola", category="pizzas"), [])

    def test_found_items_spell_out_their_modifier_groups(self):
        """The LLM describes the choices, and picks their ids, from one call."""
        found = find_items(manifest_spec(), CartItemSearch(query="margherita"))
        self.assertEqual(found.currency, "CAD")
        groups = found.items[0].modifierGroups
        self.assertEqual([group.id for group in groups], ["size", "toppings"])
        self.assertEqual([option.id for option in groups[0].options], ["medium", "large"])

    def test_too_many_items(self):
        with patch("smarter.apps.frontoffice.catalog.cart.search.MAX_FOUND_ITEMS", 1):
            found = find_items(manifest_spec(), CartItemSearch(query=""))
        self.assertEqual(([item.id for item in found.items], found.more), (["margherita"], True))
