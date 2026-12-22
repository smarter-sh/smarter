"""
The cart's models: what the LLM asks for, the cart that Smarter keeps, and what a search of a Catalog finds.

These Pydantic models are the whole interface between the LLM and the cart (ADR-031). They fall into three groups:

- **Requests**, which the LLM sends as a tool call's arguments: :class:`CartLineRequest` adds a line,
  :class:`CartLineChange` changes one, :class:`CartLineRemoval` removes one, and :class:`CartItemSearch` looks items
  up. Their JSON Schemas are the tools' parameters, so the LLM is told exactly what each tool takes, and a call
  whose arguments don't fit is refused with Pydantic's message, which tells the LLM what to fix.
- **The cart**, which Smarter keeps and returns after every change: :class:`Cart`, its :class:`CartLine` objects,
  and their :class:`CartModifier` and :class:`CartOption` picks. A line holds the names and prices of when it was
  added, so that the cart reads the same to the customer even if the Catalog changes, until
  :func:`~.lines.recheck` prices it again before the checkout. An order Interview saves the cart, as JSON, in
  :attr:`~smarter.apps.frontoffice.interview.models.InterviewSession.cart`.
- **Search results**: :class:`CartFoundItems`, the items that :func:`~.search.find_items` found, each a
  :class:`CartFoundItem` with its modifier groups spelled out in full, so that the LLM can describe the choices
  without a second call.

Every model refuses a field that it doesn't know (``extra="forbid"``), so that a field that the LLM misspells, e.g.
``qty`` for ``quantity``, is an error that it can correct, rather than a value that is quietly ignored. Field names are
camelCase, as in the Catalog's manifest, because the LLM reads both. Prices are :class:`~decimal.Decimal`, and their
JSON is a string such as ``"15.50"``, so that they stay exact.

For example, the arguments of a call that adds two large Margheritas without basil:

.. code-block:: json

    {"itemId": "margherita", "quantity": 2, "modifiers": [{"group": "size", "options": ["large"]}],
     "removals": ["basil"]}
"""

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.frontoffice.catalog.manifest.models.catalog.const import (
    MAX_NAME_LENGTH,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpecModifierGroup,
)

from .const import MAX_NOTE_LENGTH, ZERO


class CartModel(BaseModel):
    """
    The base of the cart's models: their JSON uses the models' field names, and nothing else.

    The LLM reads and writes this JSON, so a field that it misspells is an error, not a value that is quietly
    ignored.
    """

    model_config = ConfigDict(extra="forbid")


class CartPick(CartModel):
    """The options that a line picks in one of its item's modifier groups."""

    group: str = Field(..., description="The id of the modifier group, e.g. size.")
    options: list[str] = Field(..., description="The ids of the options that it picks, e.g. [large].")


class CartLineRequest(CartModel):
    """A line to add to a cart: what the LLM asks for."""

    itemId: str = Field(..., description="The id of the item, as find_items returns it.")
    quantity: int = Field(default=1, ge=1, description="How many of it, with the same choices. Defaults to 1.")
    modifiers: list[CartPick] = Field(
        default_factory=list,
        description="The options that it picks in each of the item's modifier groups. A group whose min is 1 or more "
        "must be picked.",
    )
    removals: list[str] = Field(
        default_factory=list, description="The ingredients to leave off, from the item's removable list."
    )
    note: str = Field(
        default="", max_length=MAX_NOTE_LENGTH, description="What the customer asks for that no option covers."
    )


class CartLineChange(CartModel):
    """A change to one line of a cart.

    A field that is left out keeps its value.
    """

    lineId: int = Field(..., description="The id of the line, as the cart shows it.")
    quantity: Optional[int] = Field(default=None, ge=1, description="The new quantity.")
    modifiers: Optional[list[CartPick]] = Field(
        default=None, description="The line's picks, all of them: they replace the line's picks."
    )
    removals: Optional[list[str]] = Field(
        default=None, description="The ingredients to leave off, all of them: they replace the line's removals."
    )
    note: Optional[str] = Field(default=None, max_length=MAX_NOTE_LENGTH, description="The new note.")


class CartLineRemoval(CartModel):
    """The line to take out of a cart."""

    lineId: int = Field(..., description="The id of the line, as the cart shows it.")


class CartItemSearch(CartModel):
    """What to look for in a Catalog."""

    query: str = Field(
        default="",
        max_length=MAX_NAME_LENGTH,
        description="Words to look for in the items' names, descriptions, tags and categories. Empty for every item.",
    )
    category: str = Field(default="", description="The id of a category, to look only in it. Empty for all of them.")


class CartOption(CartModel):
    """An option that a line picked, with its price when it was picked."""

    id: str = Field(..., description="The option's id.")
    name: str = Field(..., description="The option's name.")
    price: Decimal = Field(..., description="Its price: what it adds, or, in a group that replaces it, the price.")


class CartModifier(CartModel):
    """The options that a line picked in one modifier group."""

    group: str = Field(..., description="The group's id.")
    name: str = Field(..., description="The group's name.")
    options: list[CartOption] = Field(default_factory=list, description="The options that it picked.")


class CartLine(CartModel):
    """One line of a cart: an item, its choices, how many, and what it costs."""

    lineId: int = Field(..., description="The line's id, by which it is changed or removed.")
    itemId: str = Field(..., description="The item's id in the Catalog.")
    name: str = Field(..., description="The item's name.")
    quantity: int = Field(..., description="How many of it.")
    modifiers: list[CartModifier] = Field(default_factory=list, description="The options that it picked.")
    removals: list[str] = Field(default_factory=list, description="The ingredients that it leaves off.")
    note: str = Field(default="", description="What the customer asked for that no option covers.")
    unitPrice: Decimal = Field(..., description="What one costs, with its options.")
    total: Decimal = Field(..., description="The unit price times the quantity.")


class Cart(CartModel):
    """A customer's cart: its lines, and their subtotal, in the Catalog's currency."""

    currency: str = Field(..., description="The ISO 4217 code of the prices' currency.")
    lines: list[CartLine] = Field(default_factory=list, description="The lines, in the order they were added.")
    subtotal: Decimal = Field(default=ZERO, description="The sum of the lines' totals.")


class CartFoundItem(CartModel):
    """An item of a Catalog, with its modifier groups in full, as the LLM reads it."""

    id: str
    name: str
    category: Optional[str] = None
    description: Optional[str] = None
    price: Decimal
    available: bool
    tags: list[str] = Field(default_factory=list)
    removable: list[str] = Field(default_factory=list)
    maxQuantity: int
    modifierGroups: list[SAMCatalogSpecModifierGroup] = Field(default_factory=list)


class CartFoundItems(CartModel):
    """The items that a search of a Catalog found."""

    currency: str = Field(..., description="The ISO 4217 code of the prices' currency.")
    items: list[CartFoundItem] = Field(default_factory=list, description="The items, in the Catalog's order.")
    more: bool = Field(default=False, description="Whether more items matched than these.")


__all__ = [
    "Cart",
    "CartFoundItem",
    "CartFoundItems",
    "CartItemSearch",
    "CartLine",
    "CartLineChange",
    "CartLineRemoval",
    "CartLineRequest",
    "CartModel",
    "CartModifier",
    "CartOption",
    "CartPick",
]
