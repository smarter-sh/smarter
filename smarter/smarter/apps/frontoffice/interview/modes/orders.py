"""
An order's lines, total and confirmation, and the confirmation of a booking.

An order is priced in one of two ways. A manifest's own multiple choice steps can give their options a price, and
:func:`order_lines` turns the options that a person picked into lines. A cart step takes its items from a Catalog, and
:func:`cart_line` turns each line of the run's cart (:func:`cart_of`) into a line of the record, with its modifiers,
removals and note. :func:`order_of` adds them up, in :class:`~decimal.Decimal`, so that no total is rounded.

Before an order or a booking is recorded, the person confirms it. :func:`confirm_step` builds the step that asks, and
:func:`confirmation_question` writes the question: the order in words (:func:`order_text`), with its total, or the
booking's answers. :data:`~smarter.apps.frontoffice.interview.modes.const.CHANGE` takes the person back to the first step.
"""

from decimal import Decimal
from typing import Optional

from smarter.apps.frontoffice.catalog.cart import Cart, CartLine
from smarter.apps.frontoffice.interview.engine import steps_of
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewMode,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.answers import (
    latest_answers,
    record_answers,
)
from smarter.apps.frontoffice.interview.modes.const import CHANGE, CONFIRM
from smarter.apps.frontoffice.interview.modes.models import (
    InterviewRecordModifier,
    InterviewRecordOrder,
    InterviewRecordOrderLine,
)
from smarter.apps.frontoffice.interview.modes.quotes import (
    QUOTE_FAILED_TEXT,
    QUOTE_REJECTED_TEXT,
    quoted_order,
    saved_quote,
)


def confirm_step(question: str) -> SAMInterviewSpecStep:
    """
    Return the step that asks a person to confirm an order or a booking.

    :param question: What it asks: the order and its total, or the booking.
    :returns: The step, a multiple choice of :data:`~smarter.apps.frontoffice.interview.modes.const.CONFIRM` and :data:`~smarter.apps.frontoffice.interview.modes.const.CHANGE`.
    """
    step = SAMInterviewSpecStep.model_construct(
        name=CONFIRM_STEP,
        type=SAMInterviewStepType.MULTIPLE_CHOICE.value,
        prompt=question,
        options=[CONFIRM, CHANGE],
        next=[],
    )
    return step


def format_money(amount: Decimal, currency: str) -> str:
    """
    Return an amount of money, with two decimals and its currency, e.g. 25.00 USD.

    :param amount: The amount.
    :param currency: Its ISO 4217 code.
    :returns: The text.
    """
    return f"{amount:.2f} {currency}"


def price_of(price: Optional[float]) -> Decimal:
    """
    Return a priced option's price as a decimal.

    An option's price is read from its manifest as a float. It is turned into a decimal through its text, e.g.
    ``"1.1"``, which is the price as it was written: ``Decimal(1.1)`` would keep the float's binary error, and be
    ``1.100000000000000088817841970012523233890533447265625``.

    :param price: The option's price, or None for an option without one.
    :returns: The price, or 0.
    """
    if price is None:
        return Decimal("0")
    text = str(price)
    return Decimal(text)


def order_lines(step: SAMInterviewSpecStep, picks: list[int]) -> list[InterviewRecordOrderLine]:
    """
    Return the items that a person ordered in a step: each option that they picked, as often as they picked it.

    :param step: A multiple choice whose options have prices.
    :param picks: The answer's picks, an option's number once for each one ordered, e.g. [1, 1, 2].
    :returns: The lines, in the order of the options.
    """
    lines = []
    for number, option in enumerate(step.priced_options, start=1):
        quantity = picks.count(number)
        if not quantity:
            continue
        price = price_of(option.price)
        line = InterviewRecordOrderLine(item=option.text, quantity=quantity, price=price, total=price * quantity)
        lines.append(line)
    return lines


def cart_line(line: CartLine) -> InterviewRecordOrderLine:
    """
    Return a line of a cart as a line of the run's record.

    :param line: The cart's line, priced from its Catalog.
    :returns: The record's line, with the item's id, its modifiers, removals and note.
    """
    modifiers = []
    for modifier in line.modifiers:
        option_ids = [option.id for option in modifier.options]
        option_names = [option.name for option in modifier.options]
        record_modifier = InterviewRecordModifier(
            group=modifier.group, name=modifier.name, options=option_ids, option_names=option_names
        )
        modifiers.append(record_modifier)
    record_line = InterviewRecordOrderLine(
        item=line.name,
        quantity=line.quantity,
        price=line.unitPrice,
        total=line.total,
        item_id=line.itemId,
        modifiers=modifiers,
        removals=list(line.removals),
        note=line.note,
    )
    return record_line


def cart_of(run: InterviewSession) -> Optional[Cart]:
    """
    Return a run's cart.

    :param run: A run of an order.
    :returns: The cart that its cart step filled, or None if the person hasn't reached the cart step.
    """
    if not isinstance(run.cart, dict):
        return None
    cart = Cart.model_validate(run.cart)
    return cart


def order_of(run: InterviewSession) -> InterviewRecordOrder:
    """
    Return the order that a run's answers make.

    :param run: A run of an order.
    :returns: Its lines, from its cart and from every step whose options have prices, its total, and the charges
        and amount due of the run's quote, if its quote tool priced it.
    """
    interview = run.interview
    answers = latest_answers(run)
    lines: list[InterviewRecordOrderLine] = []
    cart = cart_of(run)
    if cart is not None:
        for each_line in cart.lines:
            lines.append(cart_line(each_line))
    for step in steps_of(interview):
        answer = answers.get(step.name)
        if answer is None or not step.has_prices:
            continue
        lines.extend(order_lines(step, answer.picks))
    total = Decimal("0")
    for line in lines:
        total += line.total
    catalog_name = ""
    if interview.catalog is not None:
        catalog_name = interview.catalog.name
    order = InterviewRecordOrder(currency=interview.currency, catalog=catalog_name, lines=lines, total=total)
    # an order whose quote tool priced it has the tool's charges, and the amount that the person confirms.
    priced = quoted_order(run, order)
    return priced


def line_description(line: InterviewRecordOrderLine) -> str:
    """
    Return what a line of an order is, in words: its item, then its options, removals and note.

    :param line: The line.
    :returns: E.g. ``Margherita (Size: Large; Extra toppings: Mushrooms; no basil; "well done")``, or only the item's
        name for a line without choices.
    """
    details = []
    for modifier in line.modifiers:
        names = ", ".join(modifier.option_names)
        details.append(f"{modifier.name}: {names}")
    for removal in line.removals:
        details.append(f"no {removal}")
    if line.note:
        details.append(f'"{line.note}"')
    if not details:
        return line.item
    joined = "; ".join(details)
    return f"{line.item} ({joined})"


def order_text(order: InterviewRecordOrder) -> str:
    """
    Return an order in words, for the person.

    :param order: The order.
    :returns: Its lines and total, in Markdown, then the quote's charges and the amount due, if it has them.
    """
    lines = []
    for line in order.lines:
        lines.append(f"- {line.quantity} × {line_description(line)}: {format_money(line.total, order.currency)}")
    if not lines:
        lines.append("- Nothing")
    lines.append("")
    lines.append(f"Total: {format_money(order.total, order.currency)}")
    if order.grand_total is not None:
        for charge in order.charges:
            lines.append(f"{charge.label}: {format_money(charge.amount, order.currency)}")
        lines.append(f"Amount due: {format_money(order.grand_total, order.currency)}")
    text = "\n".join(lines)
    return text


def confirmation_question(run: InterviewSession) -> str:
    """
    Return what the confirmation of an order or a booking asks.

    :param run: The run.
    :returns: The question, with the order and its total, or the answers that make the booking. An order with a
        quote tool shows the quote's charges and the amount due, or, if the tool refused the order or failed, why it
        can't be placed yet.
    """
    if run.interview.mode == SAMInterviewMode.ORDER.value:
        order = order_of(run)
        question = f"Your order:\n\n{order_text(order)}\n\nWould you like to place it?"
        if not run.interview.quote_tool:
            return question
        quote = saved_quote(run)
        if quote is None or quote.status == "failed":
            return f"Your order:\n\n{order_text(order)}\n\n{QUOTE_FAILED_TEXT}"
        if quote.status == "rejected":
            reason = quote.reason or "the shop refused it."
            refusal = QUOTE_REJECTED_TEXT.format(reason=reason)
            return f"Your order:\n\n{order_text(order)}\n\n{refusal}"
        if quote.message:
            question = f"Your order:\n\n{order_text(order)}\n\n{quote.message}\n\nWould you like to place it?"
        return question
    lines = ["Your booking:", ""]
    for answer in record_answers(run):
        value = "; ".join(answer.picks)
        if answer.other:
            value = answer.other if not value else f"{value}; {answer.other}"
        lines.append(f"- {answer.question} {value}")
    lines.append("")
    lines.append("Would you like to book it?")
    text = "\n".join(lines)
    return text


__all__ = [
    "confirm_step",
    "format_money",
    "price_of",
    "order_lines",
    "cart_line",
    "cart_of",
    "order_of",
    "line_description",
    "order_text",
    "confirmation_question",
]
