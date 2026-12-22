"""
Smarter API Manifest - Catalog.spec: what a business sells.

.. code-block:: yaml

    spec:
      currency: USD
      categories:
        - id: pizzas
          name: Pizzas
      modifierGroups:
        - id: size
          name: Size
          pricing: replace
          min: 1
          max: 1
          options:
            - id: medium
              name: Medium
              price: 12.00
            - id: large
              name: Large
              price: 15.50
        - id: toppings
          name: Toppings
          max: 2
          options:
            - id: mushrooms
              name: Mushrooms
              price: 1.25
            - id: olives
              name: Olives
              price: 1.00
      items:
        - id: margherita
          name: Margherita
          category: pizzas
          price: 12.00
          tags: [vegetarian]
          modifierGroups: [size, toppings]
          removable: [basil]

An item names the modifier groups that apply to it, so that one group, e.g. the toppings, serves every pizza. A
group's ``min`` and ``max`` say how many of its options a customer picks: exactly one (``min: 1``, ``max: 1``), up
to two (``max: 2``), and so on. Prices are decimals, exact to the cent, in ``currency``.
"""

from decimal import Decimal
from typing import Annotated, ClassVar, Literal, Optional

from pydantic import ConfigDict, Field, model_validator

from smarter.apps.frontoffice.catalog.manifest.enum import SAMCatalogPricing
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.models import AbstractSAMOwnedSpecBase, AbstractSAMSpecBase

from .const import (
    DEFAULT_CURRENCY,
    DEFAULT_MAX_QUANTITY,
    ID_PATTERN,
    MANIFEST_KIND,
    MAX_CATEGORIES,
    MAX_DESCRIPTION_LENGTH,
    MAX_ITEMS,
    MAX_MODIFIER_GROUPS,
    MAX_NAME_LENGTH,
    MAX_OPTIONS,
    MAX_PRICE_DECIMALS,
    MAX_PRICE_DIGITS,
    MAX_QUANTITY,
    MAX_REMOVABLE,
    MAX_TAGS,
)

MODULE_IDENTIFIER = f"{MANIFEST_KIND}.spec"
"""The prefix of the spec's field descriptions, e.g. Catalog.spec.items."""

CatalogId = Annotated[str, Field(pattern=ID_PATTERN)]
"""An id in a Catalog, which an order's lines name, and which never changes when a name does."""

CatalogPrice = Annotated[Decimal, Field(ge=0, max_digits=MAX_PRICE_DIGITS, decimal_places=MAX_PRICE_DECIMALS)]
"""A price, in the Catalog's currency: a decimal, never a binary fraction, so that totals are exact."""

ADD = SAMCatalogPricing.ADD.value
REPLACE = SAMCatalogPricing.REPLACE.value


def duplicate_ids(ids: list[str]) -> list[str]:
    """
    Return the ids that occur more than once in a list, in the order in which they first repeat.

    :param ids: The ids.
    :returns: The ids that repeat, each once.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    for identifier in ids:
        if identifier in seen and identifier not in duplicates:
            duplicates.append(identifier)
        seen.add(identifier)
    return duplicates


def require_unique(ids: list[str], field: str) -> None:
    """
    Raise an error if an id occurs more than once.

    :param ids: The ids of one list of the manifest.
    :param field: The list's place in the manifest, for the error message, e.g. ``items``.
    :raises SAMValidationError: If an id repeats.
    """
    duplicates = duplicate_ids(ids)
    if duplicates:
        raise SAMValidationError(f"{field}: each id must be unique, and these repeat: {', '.join(duplicates)}.")


class SAMCatalogSpecPart(AbstractSAMSpecBase):
    """
    Base class of the objects in a Catalog's spec.

    It refuses a field that it doesn't know, so that a misspelled ``price`` is an error, not an item that costs
    nothing.
    """

    model_config = ConfigDict(extra="forbid")


class SAMCatalogSpecCategory(SAMCatalogSpecPart):
    """Smarter API Catalog Manifest Catalog.spec.categories[]: a section of the menu, e.g. Pizzas."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".categories"

    id: CatalogId = Field(..., description=f"{class_identifier}.id[str]: the category's id, which items name.")
    name: str = Field(
        ..., min_length=1, max_length=MAX_NAME_LENGTH, description=f"{class_identifier}.name[str]: its name."
    )
    description: Optional[str] = Field(
        default=None,
        max_length=MAX_DESCRIPTION_LENGTH,
        description=f"{class_identifier}.description[str]: what it holds. Optional.",
    )


class SAMCatalogSpecModifierOption(SAMCatalogSpecPart):
    """Smarter API Catalog Manifest Catalog.spec.modifierGroups[].options[]: one choice, e.g. Large, or Mushrooms."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".modifierGroups.options"

    id: CatalogId = Field(..., description=f"{class_identifier}.id[str]: the option's id, unique in its group.")
    name: str = Field(
        ..., min_length=1, max_length=MAX_NAME_LENGTH, description=f"{class_identifier}.name[str]: its name."
    )
    price: CatalogPrice = Field(
        default=Decimal("0"),
        description=(
            f"{class_identifier}.price[decimal]: what it adds to the item's price, or, in a group whose pricing is "
            "replace, the item's price. Defaults to 0."
        ),
    )
    available: bool = Field(
        default=True,
        description=f"{class_identifier}.available[bool]: whether a customer may pick it today. Defaults to true.",
    )


class SAMCatalogSpecModifierGroup(SAMCatalogSpecPart):
    """
    Smarter API Catalog Manifest Catalog.spec.modifierGroups[]: a choice that changes an item, e.g. Size or Toppings.

    Items name the groups that apply to them, so that one group serves many items.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".modifierGroups"

    id: CatalogId = Field(..., description=f"{class_identifier}.id[str]: the group's id, which items name.")
    name: str = Field(
        ..., min_length=1, max_length=MAX_NAME_LENGTH, description=f"{class_identifier}.name[str]: its name."
    )
    description: Optional[str] = Field(
        default=None,
        max_length=MAX_DESCRIPTION_LENGTH,
        description=f"{class_identifier}.description[str]: what it asks the customer. Optional.",
    )
    min: int = Field(
        default=0,
        ge=0,
        le=MAX_OPTIONS,
        description=f"{class_identifier}.min[int]: the fewest options that a customer picks. Defaults to 0.",
    )
    max: int = Field(
        default=1,
        ge=1,
        le=MAX_OPTIONS,
        description=f"{class_identifier}.max[int]: the most options that a customer picks. Defaults to 1.",
    )
    pricing: Literal[tuple(SAMCatalogPricing.all())] = Field(  # type: ignore[valid-type]
        default=ADD,
        description=(
            f"{class_identifier}.pricing[str]: how an option's price changes the item's: {ADD} adds it, and "
            f"{REPLACE} makes it the item's price, e.g. a size. One of: {SAMCatalogPricing.all()}. Defaults to {ADD}."
        ),
    )
    options: list[SAMCatalogSpecModifierOption] = Field(
        ...,
        min_length=1,
        max_length=MAX_OPTIONS,
        description=f"{class_identifier}.options[list]: the choices, 1 to {MAX_OPTIONS}.",
    )

    @model_validator(mode="after")
    def validate_picks(self) -> "SAMCatalogSpecModifierGroup":
        """
        Validate that the group's ``min`` and ``max`` can be met, and that a group that replaces the price takes one pick.

        :returns: The group.
        :raises SAMValidationError: If min is more than max, max is more than the options, an option's id repeats, or
            a replace group doesn't take exactly one pick.
        """
        field = f"modifierGroups.{self.id}"
        if self.min > self.max:
            raise SAMValidationError(f"{field}: min ({self.min}) is more than max ({self.max}).")
        if self.max > len(self.options):
            raise SAMValidationError(f"{field}: max ({self.max}) is more than its {len(self.options)} options.")
        option_ids = [option.id for option in self.options]
        require_unique(option_ids, f"{field}.options")
        if self.pricing == REPLACE and (self.min != 1 or self.max != 1):
            raise SAMValidationError(
                f"{field}: a group whose pricing is {REPLACE} takes exactly one pick: min 1, max 1."
            )
        return self


class SAMCatalogSpecItem(SAMCatalogSpecPart):
    """Smarter API Catalog Manifest Catalog.spec.items[]: something that a customer can order, e.g. a Margherita."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".items"

    id: CatalogId = Field(..., description=f"{class_identifier}.id[str]: the item's id, which an order's lines name.")
    name: str = Field(
        ..., min_length=1, max_length=MAX_NAME_LENGTH, description=f"{class_identifier}.name[str]: its name."
    )
    category: Optional[CatalogId] = Field(
        default=None,
        description=f"{class_identifier}.category[str]: the id of its category. Optional.",
    )
    description: Optional[str] = Field(
        default=None,
        max_length=MAX_DESCRIPTION_LENGTH,
        description=f"{class_identifier}.description[str]: what it is, which the LLM reads to the customer. Optional.",
    )
    price: CatalogPrice = Field(
        ...,
        description=(
            f"{class_identifier}.price[decimal]: what one costs, before its modifiers. A group whose pricing is "
            f"{REPLACE} sets the price instead."
        ),
    )
    available: bool = Field(
        default=True,
        description=f"{class_identifier}.available[bool]: whether a customer may order it today. Defaults to true.",
    )
    tags: list[Annotated[str, Field(min_length=1, max_length=MAX_NAME_LENGTH)]] = Field(
        default_factory=list,
        max_length=MAX_TAGS,
        description=f"{class_identifier}.tags[list]: words that describe it, e.g. vegetarian or spicy. Optional.",
    )
    modifierGroups: list[CatalogId] = Field(
        default_factory=list,
        max_length=MAX_MODIFIER_GROUPS,
        description=f"{class_identifier}.modifierGroups[list]: the ids of the modifier groups that apply to it.",
    )
    removable: list[Annotated[str, Field(min_length=1, max_length=MAX_NAME_LENGTH)]] = Field(
        default_factory=list,
        max_length=MAX_REMOVABLE,
        description=f"{class_identifier}.removable[list]: the ingredients that a customer may leave off. Optional.",
    )
    maxQuantity: int = Field(
        default=DEFAULT_MAX_QUANTITY,
        ge=1,
        le=MAX_QUANTITY,
        description=(
            f"{class_identifier}.maxQuantity[int]: the most of it, with the same choices, in one line of an order. "
            f"Defaults to {DEFAULT_MAX_QUANTITY}."
        ),
    )


class SAMCatalogSpec(AbstractSAMOwnedSpecBase):
    """Smarter API Catalog Manifest Catalog.spec."""

    model_config = ConfigDict(extra="forbid")

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    currency: str = Field(
        default=DEFAULT_CURRENCY,
        pattern=r"^[A-Z]{3}$",
        description=(
            f"{class_identifier}.currency[str]: the ISO 4217 code of the prices' currency, e.g. EUR. "
            f"Defaults to {DEFAULT_CURRENCY}."
        ),
    )
    categories: list[SAMCatalogSpecCategory] = Field(
        default_factory=list,
        max_length=MAX_CATEGORIES,
        description=f"{class_identifier}.categories[list]: the sections of the menu, in the order shown. Optional.",
    )
    modifierGroups: list[SAMCatalogSpecModifierGroup] = Field(
        default_factory=list,
        max_length=MAX_MODIFIER_GROUPS,
        description=f"{class_identifier}.modifierGroups[list]: the choices that change items. Optional.",
    )
    items: list[SAMCatalogSpecItem] = Field(
        ...,
        min_length=1,
        max_length=MAX_ITEMS,
        description=f"{class_identifier}.items[list]: what can be ordered, 1 to {MAX_ITEMS} items.",
    )

    @model_validator(mode="after")
    def validate_references(self) -> "SAMCatalogSpec":
        """
        Validate that ids are unique, and that every category and modifier group that an item names exists.

        :returns: The spec.
        :raises SAMValidationError: If an id repeats, an item names a category or a group that doesn't exist, names
            a group twice, or has more than one group whose pricing is replace.
        """
        category_ids = [category.id for category in self.categories]
        require_unique(category_ids, "categories")
        groups: dict[str, SAMCatalogSpecModifierGroup] = {}
        for each_group in self.modifierGroups:
            groups[each_group.id] = each_group
        group_ids = [group.id for group in self.modifierGroups]
        require_unique(group_ids, "modifierGroups")
        item_ids = [item.id for item in self.items]
        require_unique(item_ids, "items")
        for item in self.items:
            field = f"items.{item.id}"
            if item.category is not None and item.category not in category_ids:
                raise SAMValidationError(f"{field}: there is no category {item.category}.")
            require_unique(item.modifierGroups, f"{field}.modifierGroups")
            replacing = []
            for group_id in item.modifierGroups:
                group = groups.get(group_id)
                if group is None:
                    raise SAMValidationError(f"{field}: there is no modifier group {group_id}.")
                if group.pricing == REPLACE:
                    replacing.append(group_id)
            if len(replacing) > 1:
                raise SAMValidationError(
                    f"{field}: only one of its groups may set its price, and these all do: {', '.join(replacing)}."
                )
        return self


__all__ = [
    "CatalogId",
    "CatalogPrice",
    "SAMCatalogSpec",
    "SAMCatalogSpecCategory",
    "SAMCatalogSpecItem",
    "SAMCatalogSpecModifierGroup",
    "SAMCatalogSpecModifierOption",
    "duplicate_ids",
    "require_unique",
]
