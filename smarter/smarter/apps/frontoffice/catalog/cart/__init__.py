"""
A customer's cart: the lines of an order taken from a :class:`~smarter.apps.frontoffice.catalog.models.Catalog`.

Smarter owns the cart, and the LLM only asks for changes to it (ADR-039). Each change is checked against the
Catalog, and refused with what to correct, if it breaks one of the Catalog's rules: an item or an option that
doesn't exist or isn't available today, a modifier group with too few or too many picks, a removal that the item
doesn't allow, or a quantity above the item's ``maxQuantity``. Every price and total is computed here, from the
Catalog, in decimals, so that it is exact to the cent, and never taken from the LLM.

A line's price is the item's price, or the price of the option that it picked in a group whose pricing is
``replace`` (e.g. a size), plus the price of each option that it picked in a group whose pricing is ``add`` (e.g. a
topping), times its quantity.

The package's modules:

- :mod:`.models`: the cart, the requests that change it, and what a search finds.
- :mod:`.lookups`: a Catalog's spec, and its items, groups and options by id.
- :mod:`.availability`: whether an item or an option can be ordered now, which an inventory will answer later.
- :mod:`.pricing`: checks one line against the Catalog, and prices it.
- :mod:`.lines`: adds, changes and removes lines, and checks a cart before its checkout.
- :mod:`.search`: finds a Catalog's items.

Everything in this package is plain logic over a Catalog's spec, with no database access, so that it is easy to test. An order
Interview's ``cart`` step keeps its cart in :attr:`~smarter.apps.frontoffice.interview.models.InterviewSession.cart`: see
:mod:`smarter.apps.frontoffice.interview.llm.cart`.
"""

from .const import MAX_FOUND_ITEMS, MAX_LINES, MAX_NOTE_LENGTH
from .lines import add_line, change_line, checkout_errors, recheck, remove_line
from .lookups import CatalogNotLoadedError, spec_of
from .models import (
    Cart,
    CartFoundItem,
    CartFoundItems,
    CartItemSearch,
    CartLine,
    CartLineChange,
    CartLineRemoval,
    CartLineRequest,
    CartModifier,
    CartOption,
    CartPick,
)
from .pricing import priced_line, request_of
from .search import find_items

__all__ = [
    "MAX_FOUND_ITEMS",
    "MAX_LINES",
    "MAX_NOTE_LENGTH",
    "Cart",
    "CartFoundItem",
    "CartFoundItems",
    "CartItemSearch",
    "CartLine",
    "CartLineChange",
    "CartLineRemoval",
    "CartLineRequest",
    "CartModifier",
    "CartOption",
    "CartPick",
    "CatalogNotLoadedError",
    "add_line",
    "change_line",
    "checkout_errors",
    "find_items",
    "priced_line",
    "recheck",
    "remove_line",
    "request_of",
    "spec_of",
]
