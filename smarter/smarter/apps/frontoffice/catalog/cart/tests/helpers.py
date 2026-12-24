"""Helpers of the cart's tests: requests for lines of the Catalog test manifest's pizza menu."""

from decimal import Decimal
from typing import Optional

from smarter.apps.frontoffice.catalog.cart.models import CartLineRequest, CartPick
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import SAMCatalogSpec
from smarter.apps.frontoffice.catalog.tests.helpers import manifest_spec


def margherita(size: str = "large", toppings: tuple[str, ...] = (), quantity: int = 1) -> CartLineRequest:
    """
    Return a request for margheritas of one size, with toppings.

    The menu's prices: a medium is 12.00, a large 15.50, mushrooms add 1.25, and pepperoni 1.75. Olives aren't
    available.

    :param size: The size's option id, medium or large.
    :param toppings: The toppings' option ids.
    :param quantity: How many.
    :returns: The request.
    """
    picks = [CartPick(group="size", options=[size])]
    if toppings:
        picks.append(CartPick(group="toppings", options=list(toppings)))
    request = CartLineRequest(itemId="margherita", quantity=quantity, modifiers=picks)
    return request


def cola(quantity: int = 1) -> CartLineRequest:
    """
    Return a request for colas, at 2.00 each, at most 6 on a line.

    :param quantity: How many.
    :returns: The request.
    """
    request = CartLineRequest(itemId="cola", quantity=quantity)
    return request


def changed_spec(large_price: Optional[str] = None, cola_available: bool = True) -> SAMCatalogSpec:
    """
    Return the test menu as its owner changed it after a cart was filled: a new price, or an item sold out.

    The spec's models are frozen, so the change is made to its data, from which a new spec is validated.

    :param large_price: The large size's new price, e.g. ``"16.00"``, or None to keep 15.50.
    :param cola_available: False if the cola is sold out.
    :returns: The changed spec.
    """
    data = manifest_spec().model_dump()
    if large_price is not None:
        data["modifierGroups"][0]["options"][1]["price"] = Decimal(large_price)
    data["items"][1]["available"] = cola_available
    spec = SAMCatalogSpec(**data)
    return spec
