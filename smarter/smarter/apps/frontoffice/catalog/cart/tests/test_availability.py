"""Test :mod:`smarter.apps.frontoffice.catalog.cart.availability`: whether an item or an option can be ordered now."""

from smarter.apps.frontoffice.catalog.cart import availability
from smarter.apps.frontoffice.catalog.cart.availability import (
    item_is_available,
    option_is_available,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpecItem,
    SAMCatalogSpecModifierOption,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAvailability(SmarterTestBase):
    """The Catalog's flags decide, whatever the quantity, until an inventory answers here."""

    def test_item(self):
        """An item is available as its flag says, in any quantity."""
        offered = SAMCatalogSpecItem(id="cola", name="Cola", price=2)  # type: ignore[arg-type]
        off_the_menu = SAMCatalogSpecItem(id="cola", name="Cola", price=2, available=False)  # type: ignore[arg-type]
        self.assertTrue(item_is_available(offered))
        self.assertTrue(item_is_available(offered, quantity=50))
        self.assertFalse(item_is_available(off_the_menu))

    def test_option(self):
        """An option is available as its flag says."""
        offered = SAMCatalogSpecModifierOption(id="olives", name="Olives")
        ran_out = SAMCatalogSpecModifierOption(id="olives", name="Olives", available=False)
        self.assertTrue(option_is_available(offered))
        self.assertFalse(option_is_available(ran_out))

    def test_the_cart_asks_here(self):
        """Pricing, lookups and search all import the module's functions, so an inventory answers for all of them."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.catalog.cart import lookups, pricing, search

        self.assertIs(pricing.item_is_available, availability.item_is_available)
        self.assertIs(pricing.option_is_available, availability.option_is_available)
        self.assertIs(lookups.option_is_available, availability.option_is_available)
        self.assertIs(search.item_is_available, availability.item_is_available)
