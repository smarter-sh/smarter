"""
What an order's ``quote.tool`` said it costs: the charges that it adds to the order's total, before the person confirms.

An order may name a quote tool: any of the LLMClient's tools, e.g. an Extension that knows the shop's delivery fees and
the taxes of the customer's region (ADR-039). Once the person has answered the last step, the harness calls the tool
with the order's record so far, and :func:`quote_of` reads its result, a JSON object whose ``status`` is one of:

- ``quoted``: the tool priced the order. Its ``charges`` are what it adds, each a ``label`` and an ``amount``, a
  decimal number or string in the order's currency, negative for a discount. Its ``message``, if any, is shown with
  them, e.g. the time of delivery.
- ``rejected``: the tool refuses the order, for its ``reason``, e.g. an address outside the delivery area. The person
  changes the order, or tries again.

Smarter adds the charges to the order's total itself, in decimals (:func:`amount_due`): a total in the result is
ignored, as ADR-039 has Smarter, never a service or the LLM, do the arithmetic. The run keeps the quote in
:attr:`InterviewSession.quote <smarter.apps.frontoffice.interview.models.InterviewSession.quote>` (:func:`save_quote`), from the
confirmation to the person's choice, and forgets it when they change the order.

Any other result is a failure: the tool isn't one of the LLMClient's, a Guardrail blocked the call, the tool failed,
or its result has no status that Smarter knows. An order is never placed without its quote, so the confirmation says
that Smarter couldn't price it yet, and Confirm calls the tool again.
"""

import json
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, Field, JsonValue, ValidationError

from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes.models import (
    InterviewRecordCharge,
    InterviewRecordOrder,
)

QUOTED = "quoted"
"""The status of a result that prices the order."""

MAX_CHARGES = 20
"""The most charges that a quote may add."""

QUOTE_CALL_ID_PREFIX = "smarter_interview_quote_"
"""The start of the id of a tool call that prices an order.

A random suffix makes each call's id unique.
"""

QUOTE_FAILED_TEXT = "Smarter couldn't add the fees and taxes to your order just now. Choose Confirm to try again."
"""What the confirmation says when the quote tool failed."""

QUOTE_REJECTED_TEXT = (
    "Your order can't be placed as it is: {reason} Choose Change to change it, or Confirm to try again."
)
"""What the confirmation says when the quote tool refused the order."""


class InterviewQuote(BaseModel):
    """What an order's quote tool said, as the run keeps it."""

    status: Literal["quoted", "rejected", "failed"] = Field(
        ..., description="quoted or rejected, as the tool said, or failed."
    )
    charges: list[InterviewRecordCharge] = Field(default_factory=list, description="The charges that the tool adds.")
    message: str = Field(default="", description="What the tool said to the person with its charges, if anything.")
    reason: str = Field(
        default="",
        description="Why the tool refused the order, which the person reads, or what failed, for the prompt engineer.",
    )


def quote_failed(reason: str) -> InterviewQuote:
    """
    Return the quote of a call that failed.

    :param reason: What failed, for the prompt engineer.
    :returns: The quote.
    """
    quote = InterviewQuote(status="failed", reason=reason)
    return quote


def text_of(parsed: dict, key: str) -> str:
    """
    Return a text of a result, stripped, or empty if it has none.

    :param parsed: The result, as a JSON object.
    :param key: The text's key.
    :returns: The text.
    """
    value = parsed.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()


def charge_of(raw: JsonValue) -> InterviewRecordCharge:
    """
    Return a charge of a quote tool's result.

    :param raw: The charge, as the result gave it: a ``label`` and an ``amount``.
    :returns: The charge.
    :raises ValueError: If it isn't an object with a label and a decimal amount.
    """
    if not isinstance(raw, dict):
        raise ValueError("a charge must be an object with a label and an amount")
    amount = raw.get("amount")
    # a float such as 4.1 is read from its text, so that it is exactly 4.1, not the nearest binary fraction.
    if isinstance(amount, bool) or not isinstance(amount, (int, float, str)):
        raise ValueError("a charge's amount must be a number")
    try:
        decimal_amount = Decimal(str(amount))
    except InvalidOperation as e:
        raise ValueError(f"a charge's amount isn't a number: {amount}") from e
    if not decimal_amount.is_finite():
        raise ValueError("a charge's amount must be a finite number")
    charge = InterviewRecordCharge(label=str(raw.get("label") or "").strip(), amount=decimal_amount)
    return charge


def charges_of(raw_charges: JsonValue) -> list[InterviewRecordCharge]:
    """
    Return the charges of a quote tool's result.

    :param raw_charges: The result's ``charges``: a list of at most :data:`MAX_CHARGES`, or None for none.
    :returns: The charges.
    :raises ValueError: If they aren't a list of at most :data:`MAX_CHARGES` charges, or one isn't a label and an
        amount (see :func:`charge_of`).
    """
    if raw_charges is None:
        return []
    if not isinstance(raw_charges, list) or len(raw_charges) > MAX_CHARGES:
        raise ValueError(f"the charges must be a list of at most {MAX_CHARGES}")
    charges = []
    for raw_charge in raw_charges:
        charges.append(charge_of(raw_charge))
    return charges


def quote_of(result: str) -> InterviewQuote:
    """
    Return what a quote tool's result says.

    :param result: The tool's result, as the LLM would read it.
    :returns: The quote: ``failed`` if the result isn't a JSON object with a status that Smarter knows, or a charge
        isn't a label and an amount.
    """
    try:
        parsed = json.loads(result)
    except ValueError:
        return quote_failed("its result isn't JSON")
    if not isinstance(parsed, dict):
        return quote_failed("its result isn't a JSON object")
    status = parsed.get("status")
    if status == "rejected":
        return InterviewQuote(status="rejected", reason=text_of(parsed, "reason"))
    if status != QUOTED:
        return quote_failed("its status isn't quoted or rejected")
    try:
        charges = charges_of(parsed.get("charges"))
    except (ValueError, ValidationError) as e:
        return quote_failed(f"its charges don't fit: {e}")
    quote = InterviewQuote(status="quoted", charges=charges, message=text_of(parsed, "message"))
    return quote


def amount_due(order: InterviewRecordOrder, charges: list[InterviewRecordCharge]) -> Decimal:
    """
    Return what the person pays for an order: its total plus the charges.

    :param order: The order.
    :param charges: The quote's charges.
    :returns: The amount, in the order's currency.
    """
    amount = order.total
    for charge in charges:
        amount += charge.amount
    return amount


def saved_quote(run: InterviewSession) -> Optional[InterviewQuote]:
    """
    Return the quote that a run keeps.

    :param run: A run of an order.
    :returns: The quote, or None if the run has none.
    """
    if not run.quote:
        return None
    quote = InterviewQuote.model_validate(run.quote)
    return quote


def save_quote(run: InterviewSession, quote: Optional[InterviewQuote]) -> None:
    """
    Keep a run's quote, or forget it.

    :param run: A run of an order.
    :param quote: The quote, or None to forget the run's.
    """
    if quote is None and run.quote is None:
        return
    if quote is None:
        run.quote = None
    else:
        run.quote = quote.model_dump(mode="json")
    run.save(update_fields=["quote"])


def quoted_order(run: InterviewSession, order: InterviewRecordOrder) -> InterviewRecordOrder:
    """
    Return an order with its quote's charges and the amount due, if the run's quote priced it.

    :param run: The run.
    :param order: The order, without charges.
    :returns: The order, with ``charges`` and ``grand_total`` set from a ``quoted`` quote, or as it is.
    """
    quote = saved_quote(run)
    if quote is None or quote.status != QUOTED:
        return order
    priced = order.model_copy(update={"charges": quote.charges, "grand_total": amount_due(order, quote.charges)})
    return priced


__all__ = [
    "MAX_CHARGES",
    "QUOTED",
    "QUOTE_CALL_ID_PREFIX",
    "QUOTE_FAILED_TEXT",
    "QUOTE_REJECTED_TEXT",
    "InterviewQuote",
    "amount_due",
    "charge_of",
    "charges_of",
    "quote_failed",
    "quote_of",
    "quoted_order",
    "save_quote",
    "saved_quote",
    "text_of",
]
