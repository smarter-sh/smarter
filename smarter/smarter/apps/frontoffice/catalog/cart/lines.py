"""
Change a cart's lines, each change checked against the Catalog, and check a cart before its checkout.

These are the operations behind the LLM's cart tools: :func:`add_line`, :func:`change_line` and
:func:`remove_line`. Each one changes the :class:`~.models.Cart` in place only if the result is valid, and returns
what to correct otherwise, so a refused call leaves the cart exactly as it was. Each one also sets the cart's
subtotal again (:func:`add_subtotal`), so the subtotal is always the sum of the lines.

A line's id is one more than the highest id that the cart holds (:func:`next_line_id`), so the ids that the LLM has
seen keep naming the same lines when another line is removed. :func:`change_line` keeps the line's id and position,
and changes only the fields that the change sets: a new quantity keeps the line's picks, for example.

A line keeps the prices of when it was added, and the Catalog may change before the customer checks out, e.g. an
item sells out or a price goes up. :func:`checkout_errors` runs :func:`recheck` first, which prices every line again
from the Catalog as it is now. A line whose price changed takes the new price, and a line that is no longer allowed
stays in the cart for the customer to change or remove. Either one refuses the checkout with a message that says
what changed, so the customer never pays a price that they weren't shown.
"""

from typing import Optional

from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import SAMCatalogSpec

from .const import MAX_LINES, ZERO
from .models import Cart, CartLineChange, CartLineRequest
from .pricing import priced_line, request_of


def add_subtotal(cart: Cart) -> None:
    """
    Set a cart's subtotal to the sum of its lines' totals.

    :param cart: The cart.
    """
    subtotal = ZERO
    for line in cart.lines:
        subtotal += line.total
    cart.subtotal = subtotal


def next_line_id(cart: Cart) -> int:
    """
    Return the id of a cart's next line: one more than the highest so far, so that an id is never used twice.

    :param cart: The cart.
    :returns: The id, from 1.
    """
    highest = 0
    for line in cart.lines:
        highest = max(highest, line.lineId)
    return highest + 1


def line_at(cart: Cart, line_id: int) -> Optional[int]:
    """
    Return the position of one of a cart's lines.

    :param cart: The cart.
    :param line_id: The line's id.
    :returns: Its position in ``cart.lines``, or None if the cart has no such line.
    """
    for position, line in enumerate(cart.lines):
        if line.lineId == line_id:
            return position
    return None


def add_line(cart: Cart, spec: SAMCatalogSpec, request: CartLineRequest) -> list[str]:
    """
    Add a line to a cart, if the Catalog allows it.

    :param cart: The cart, which changes only if the line is valid.
    :param spec: The Catalog's spec.
    :param request: What the line orders.
    :returns: What to correct, or nothing if the line was added.
    """
    if len(cart.lines) >= MAX_LINES:
        return [f"A cart has at most {MAX_LINES} lines."]
    line, errors = priced_line(spec, request, next_line_id(cart))
    if line is None:
        return errors
    cart.lines.append(line)
    add_subtotal(cart)
    return []


def change_line(cart: Cart, spec: SAMCatalogSpec, change: CartLineChange) -> list[str]:
    """
    Change one of a cart's lines, if the Catalog allows the result.

    :param cart: The cart, which changes only if the changed line is valid.
    :param spec: The Catalog's spec.
    :param change: The line's id, and its new values.
    :returns: What to correct, or nothing if the line was changed.
    """
    position = line_at(cart, change.lineId)
    if position is None:
        return [f"The cart has no line {change.lineId}."]
    request = request_of(cart.lines[position])
    if change.quantity is not None:
        request.quantity = change.quantity
    if change.modifiers is not None:
        request.modifiers = change.modifiers
    if change.removals is not None:
        request.removals = change.removals
    if change.note is not None:
        request.note = change.note
    line, errors = priced_line(spec, request, change.lineId)
    if line is None:
        return errors
    cart.lines[position] = line
    add_subtotal(cart)
    return []


def remove_line(cart: Cart, line_id: int) -> list[str]:
    """
    Take one of a cart's lines out of it.

    :param cart: The cart.
    :param line_id: The line's id.
    :returns: What to correct, or nothing if the line was removed.
    """
    position = line_at(cart, line_id)
    if position is None:
        return [f"The cart has no line {line_id}."]
    del cart.lines[position]
    add_subtotal(cart)
    return []


def recheck(cart: Cart, spec: SAMCatalogSpec) -> list[str]:
    """
    Price every line of a cart again, from the Catalog as it is now, e.g. before the customer checks out.

    A line keeps the prices of when it was added until this runs, and the Catalog may have changed since. A line whose
    price changed takes the new price. A line that the Catalog no longer allows, e.g. one whose item sold out, stays
    in the cart, for the customer to change or remove.

    :param cart: The cart, whose prices and subtotal may change.
    :param spec: The Catalog's spec.
    :returns: What changed, and what to correct, or nothing if the cart is as it was.
    """
    messages = []
    for position, line in enumerate(cart.lines):
        repriced, errors = priced_line(spec, request_of(line), line.lineId)
        if repriced is None:
            reason = " ".join(errors)
            messages.append(f"Line {line.lineId} ({line.name}) can't be ordered as it is: {reason}")
            continue
        if repriced.unitPrice != line.unitPrice:
            messages.append(
                f"The price of line {line.lineId} ({line.name}) changed from {line.unitPrice} to {repriced.unitPrice}."
            )
        cart.lines[position] = repriced
    add_subtotal(cart)
    return messages


def checkout_errors(cart: Cart, spec: SAMCatalogSpec) -> list[str]:
    """
    Return why a cart can't be checked out yet.

    :param cart: The cart, which is priced again: see :func:`recheck`.
    :param spec: The Catalog's spec.
    :returns: What to tell the customer, or nothing if the cart is ready.
    """
    if not cart.lines:
        return ["The cart is empty: add something to it first."]
    return recheck(cart, spec)


__all__ = [
    "add_line",
    "add_subtotal",
    "change_line",
    "checkout_errors",
    "line_at",
    "next_line_id",
    "recheck",
    "remove_line",
]
