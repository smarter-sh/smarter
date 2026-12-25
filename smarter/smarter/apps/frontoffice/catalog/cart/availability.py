"""
Whether an item, or an option of a modifier group, can be ordered now: the one place that the cart asks.

A Catalog says what a business sells, and its ``available`` flags say what it offers today: an item that is off the
menu, or a topping that ran out for the evening. That is all that this module reads, for now.

Stock is a different question. For an operator who runs Microsoft Dynamics, SAP or another inventory system, the
Catalog and the inventory are separate systems, kept by different people, and stock changes minute by minute, per
location, with reservations and lead times that no flag in a menu can hold. So the Catalog never holds a quantity in
stock. Instead, every check of the cart goes through these functions, when a line is added or changed
(:mod:`~smarter.apps.frontoffice.catalog.cart.pricing`), when an item is looked up
(:mod:`~smarter.apps.frontoffice.catalog.cart.search`), and again at checkout (:func:`.lines.recheck`), and an
inventory, when Smarter has one, answers here, without a change to the cart, the order Interview or the Catalog's
loading.
"""

from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpecItem,
    SAMCatalogSpecModifierOption,
)


def item_is_available(item: SAMCatalogSpecItem, quantity: int = 1) -> bool:
    """
    Return whether an item can be ordered now, in a quantity.

    :param item: The item, from the Catalog.
    :param quantity: How many of it the line orders. The Catalog doesn't track stock, so it doesn't decide yet.
    :returns: The item's ``available`` flag.
    """
    available = item.available
    return available


def option_is_available(option: SAMCatalogSpecModifierOption) -> bool:
    """
    Return whether an option of a modifier group can be picked now.

    :param option: The option, from the Catalog.
    :returns: The option's ``available`` flag.
    """
    available = option.available
    return available


__all__ = ["item_is_available", "option_is_available"]
