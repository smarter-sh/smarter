"""
Check one line of a cart against its Catalog, and price it.

This is the module that enforces the Catalog's rules (ADR-039, decision 3). :func:`priced_line` takes what the LLM
asked for, a :class:`~.models.CartLineRequest`, and returns either a priced :class:`~.models.CartLine` or every
problem with the request, never both. It checks that:

- the item exists, is available today, and the quantity is at most its ``maxQuantity``;
- each pick names one of the item's modifier groups, once, and options of that group that exist, are available,
  and aren't picked twice (:func:`picks_by_group`);
- each of the item's groups has at least its ``min`` picks and at most its ``max`` (:func:`check_pick_counts`);
- each removal is one of the item's ``removable`` ingredients.

All the problems are reported together, each with what would be valid, so that the LLM can fix its call in one
attempt rather than discovering the errors one by one.

A line's price is the item's price, or the price of the option that it picked in a group whose pricing is
``replace`` (e.g. a size), plus the price of each option that it picked in a group whose pricing is ``add`` (e.g. a
topping), times its quantity (:func:`unit_price`). With the test Catalog, a large Margherita with mushrooms costs
15.50 (the size replaces the item's 12.00) plus 1.25, which is 16.75, and two of them cost 33.50. Every amount is a
:class:`~decimal.Decimal`, so the total is exact to the cent.

:func:`request_of` turns a line back into the request that made it, so that
:mod:`~smarter.apps.frontoffice.catalog.cart.lines` can change one field of a line, or price the whole cart again, by
sending the request through :func:`priced_line` once more. A line is therefore always checked by the same code, however
it was made.
"""

from decimal import Decimal
from typing import Optional

from smarter.apps.frontoffice.catalog.manifest.enum import SAMCatalogPricing
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import (
    SAMCatalogSpec,
    SAMCatalogSpecItem,
    SAMCatalogSpecModifierGroup,
    SAMCatalogSpecModifierOption,
)

from .availability import item_is_available, option_is_available
from .const import ZERO
from .lookups import groups_by_id, items_by_id, option_list, option_named
from .models import CartLine, CartLineRequest, CartModifier, CartOption, CartPick


def picks_by_group(
    item: SAMCatalogSpecItem, picks: list[CartPick], groups: dict[str, SAMCatalogSpecModifierGroup], errors: list[str]
) -> dict[str, list[SAMCatalogSpecModifierOption]]:
    """
    Return the options that a line picks in each of its item's groups, and add an error for each pick that is wrong.

    :param item: The item.
    :param picks: The line's picks.
    :param groups: The Catalog's modifier groups, by their ids.
    :param errors: The line's errors, to which this adds.
    :returns: The options that it picks, under their group's id. A wrong pick is left out.
    """
    picked: dict[str, list[SAMCatalogSpecModifierOption]] = {}
    for pick in picks:
        if pick.group not in item.modifierGroups:
            choices = ", ".join(item.modifierGroups) or "none"
            errors.append(f"{item.name} has no modifier group {pick.group}. Its groups: {choices}.")
            continue
        if pick.group in picked:
            errors.append(f"Modifier group {pick.group} is picked twice: list all of its options in one pick.")
            continue
        group = groups[pick.group]
        options = []
        for option_id in pick.options:
            option = option_named(group, option_id)
            if option is None:
                errors.append(f"{group.name} has no option {option_id}. Its options: {option_list(group)}.")
                continue
            if not option_is_available(option):
                errors.append(f"{option.name} isn't available today. {group.name}'s options: {option_list(group)}.")
                continue
            if option in options:
                errors.append(f"{option.name} is picked twice in {group.name}.")
                continue
            options.append(option)
        picked[pick.group] = options
    return picked


def check_pick_counts(
    item: SAMCatalogSpecItem,
    picked: dict[str, list[SAMCatalogSpecModifierOption]],
    groups: dict[str, SAMCatalogSpecModifierGroup],
    errors: list[str],
) -> None:
    """
    Add an error for each of an item's groups whose picks are fewer than its ``min``, or more than its ``max``.

    :param item: The item.
    :param picked: The options that the line picks, under their group's id.
    :param groups: The Catalog's modifier groups, by their ids.
    :param errors: The line's errors, to which this adds.
    """
    for group_id in item.modifierGroups:
        group = groups[group_id]
        count = len(picked.get(group_id, []))
        if count < group.min:
            errors.append(f"Pick at least {group.min} of {group.name} ({group_id}): {option_list(group)}.")
        if count > group.max:
            errors.append(f"Pick at most {group.max} of {group.name} ({group_id}).")


def unit_price(
    item: SAMCatalogSpecItem,
    picked: dict[str, list[SAMCatalogSpecModifierOption]],
    groups: dict[str, SAMCatalogSpecModifierGroup],
) -> Decimal:
    """
    Return what one of an item costs, with the options that a line picks.

    :param item: The item.
    :param picked: The options that the line picks, under their group's id, which are valid.
    :param groups: The Catalog's modifier groups, by their ids.
    :returns: The item's price, or the price of its pick in a group that replaces it, plus the price of each pick
        in a group that adds to it.
    """
    price = item.price
    added = ZERO
    for group_id in item.modifierGroups:
        group = groups[group_id]
        for option in picked.get(group_id, []):
            if group.pricing == SAMCatalogPricing.REPLACE.value:
                price = option.price
            else:
                added += option.price
    total = price + added
    return total


def priced_line(spec: SAMCatalogSpec, request: CartLineRequest, line_id: int) -> tuple[Optional[CartLine], list[str]]:
    """
    Return a line of a cart, priced from the Catalog, or what is wrong with it.

    :param spec: The Catalog's spec.
    :param request: What the line orders.
    :param line_id: The line's id.
    :returns: The line and no errors, or None and what to correct.
    """
    errors: list[str] = []
    items = items_by_id(spec)
    item = items.get(request.itemId)
    if item is None:
        errors.append(f"There is no item {request.itemId}. Look it up with find_items.")
        return None, errors
    if not item_is_available(item, request.quantity):
        errors.append(f"{item.name} isn't available today.")
    if request.quantity > item.maxQuantity:
        errors.append(f"A line may have at most {item.maxQuantity} of {item.name}.")
    groups = groups_by_id(spec)
    picked = picks_by_group(item, request.modifiers, groups, errors)
    check_pick_counts(item, picked, groups, errors)
    for removal in request.removals:
        if removal not in item.removable:
            removable = ", ".join(item.removable) or "nothing"
            errors.append(f"{removal} can't be left off {item.name}. What can: {removable}.")
    if errors:
        return None, errors
    modifiers = []
    for group_id in item.modifierGroups:
        options = picked.get(group_id, [])
        if not options:
            continue
        group = groups[group_id]
        modifier = CartModifier(group=group_id, name=group.name)
        for option in options:
            modifier.options.append(CartOption(id=option.id, name=option.name, price=option.price))
        modifiers.append(modifier)
    price = unit_price(item, picked, groups)
    line = CartLine(
        lineId=line_id,
        itemId=item.id,
        name=item.name,
        quantity=request.quantity,
        modifiers=modifiers,
        removals=list(request.removals),
        note=request.note,
        unitPrice=price,
        total=price * request.quantity,
    )
    return line, []


def request_of(line: CartLine) -> CartLineRequest:
    """
    Return what a line of a cart orders, so that it can be priced again.

    :param line: The line.
    :returns: Its item, quantity, picks, removals and note.
    """
    picks = []
    for modifier in line.modifiers:
        option_ids = [option.id for option in modifier.options]
        picks.append(CartPick(group=modifier.group, options=option_ids))
    request = CartLineRequest(
        itemId=line.itemId, quantity=line.quantity, modifiers=picks, removals=list(line.removals), note=line.note
    )
    return request


__all__ = [
    "check_pick_counts",
    "picks_by_group",
    "priced_line",
    "request_of",
    "unit_price",
]
