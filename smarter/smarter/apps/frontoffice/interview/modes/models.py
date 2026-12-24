"""
The record of a finished run, which the Interview's ``submit.tool`` receives.

:attr:`InterviewSession.result <smarter.apps.frontoffice.interview.models.InterviewSession.result>` saves it.

:class:`InterviewRecord` is what a program sees of a run: the Interview's name and version, the person who took it,
each step's answer (:class:`InterviewRecordAnswer`), and what the mode adds. An order has its lines and total
(:class:`InterviewRecordOrder`), a triage its outcome and route, an attestation its signature
(:class:`InterviewRecordSignature`), and a checklist its failed checks (:class:`InterviewRecordFailure`). Once the
submit tool has answered, the record also keeps what it said (:class:`InterviewRecordSubmission`).

Every model forbids extra fields, so the JSON that a submit tool receives has exactly the fields documented here. An
answer keeps the person's own words, and, for a field whose format has one, a typed value beside them: an address's
parts, or a date and time as ISO 8601. Amounts of money are decimals, which the JSON writes as strings, so that no
total is rounded on its way to a payment system.
"""

from decimal import Decimal
from typing import Optional, Union

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from smarter.apps.frontoffice.interview.formats.addresses import InterviewAddress


class InterviewRecordModel(BaseModel):
    """The base of the run's record: its JSON uses the models' field names, and nothing else."""

    model_config = ConfigDict(extra="forbid")


class InterviewRecordAnswer(InterviewRecordModel):
    """The answer to one step."""

    step: str = Field(..., description="The step's name.")
    question: str = Field(..., description="The question, as the person saw it.")
    picks: list[str] = Field(default_factory=list, description="The titles of the options that the person picked.")
    other: str = Field(default="", description="What the person wrote: a field's value, a note or a signature.")
    value: Optional[Union[InterviewAddress, str]] = Field(
        default=None,
        description=(
            "The typed value of a field whose format has one: an address's parts, sorted by the LLM, or a date and "
            "time as ISO 8601 with its offset from UTC, e.g. 2026-12-24T18:30:00-05:00. Null for any other answer."
        ),
    )

    def value_text(self) -> str:
        """
        Return the answer's typed value as text, as a report shows it.

        :returns: An address on one line, a date and time as ISO 8601, or empty for an answer without a typed value.
        """
        if isinstance(self.value, InterviewAddress):
            text = self.value.one_line()
            return text
        if self.value is None:
            return ""
        return self.value


class InterviewRecordModifier(InterviewRecordModel):
    """The options that a line of a Catalog's order picked in one modifier group."""

    group: str = Field(..., description="The id of the modifier group in the Catalog, e.g. size.")
    name: str = Field(..., description="The group's name, e.g. Size.")
    options: list[str] = Field(default_factory=list, description="The ids of the options that it picked.")
    option_names: list[str] = Field(default_factory=list, description="The names of those options, in the same order.")


class InterviewRecordOrderLine(InterviewRecordModel):
    """
    One line of an order.

    Prices are decimals, which the record's JSON writes as strings, e.g. ``"15.50"``, so that they are exact. A line of
    a Catalog's order also has the item's id in the Catalog, its modifiers, its removals and its note.
    """

    item: str = Field(..., description="The item's name.")
    quantity: int = Field(..., description="How many of it.")
    price: Decimal = Field(..., description="What one of it costs, with its options.")
    total: Decimal = Field(..., description="The price times the quantity.")
    item_id: str = Field(default="", description="The item's id in the Catalog, or empty for a priced option.")
    modifiers: list[InterviewRecordModifier] = Field(
        default_factory=list, description="The options that it picked in each modifier group."
    )
    removals: list[str] = Field(default_factory=list, description="The ingredients that it leaves off.")
    note: str = Field(default="", description="What the customer asked for that no option covers.")


class InterviewRecordCharge(InterviewRecordModel):
    """A charge that an order's quote tool adds to its total, e.g. delivery or a tax, or a discount, which is negative."""

    label: str = Field(..., min_length=1, max_length=200, description="What the charge is, as the person reads it.")
    amount: Decimal = Field(..., description="The amount, in the order's currency: negative for a discount.")


class InterviewRecordOrder(InterviewRecordModel):
    """An order's lines and total, in decimals, which the record's JSON writes as strings."""

    currency: str = Field(..., description="The ISO 4217 code of the prices' currency.")
    catalog: str = Field(default="", description="The name of the Catalog that the order was taken from, or empty.")
    lines: list[InterviewRecordOrderLine] = Field(default_factory=list, description="The items.")
    total: Decimal = Field(..., description="The sum of the lines' totals.")
    charges: list[InterviewRecordCharge] = Field(
        default_factory=list, description="The charges that the Interview's quote tool added, e.g. delivery and taxes."
    )
    grand_total: Optional[Decimal] = Field(
        default=None,
        description=(
            "What the person confirmed they would pay: the total plus the charges, which Smarter adds up. Null for an "
            "order without a quote tool, whose total is what the person confirmed."
        ),
    )


class InterviewRecordSignature(InterviewRecordModel):
    """An attestation's signature."""

    statement: str = Field(..., description="The statement that the person agreed to.")
    name: str = Field(..., description="The full name that the person typed to sign it.")
    version: str = Field(..., description="The Interview's version, from its manifest.")
    signed_at: str = Field(..., description="When the person signed it, in ISO 8601.")


class InterviewRecordFailure(InterviewRecordModel):
    """A check of a checklist that failed."""

    step: str = Field(..., description="The check's name.")
    check: str = Field(..., description="What it checks.")
    note: str = Field(..., description="What the person said is wrong.")


class InterviewRecordSubmission(InterviewRecordModel):
    """What the submit tool answered."""

    tool: str = Field(..., description="The tool's name.")
    status: str = Field(..., description="accepted, or rejected.")
    reason: str = Field(default="", description="Why the tool refused the record, if it did.")
    result: JsonValue = Field(default=None, description="The tool's result.")


class InterviewRecord(InterviewRecordModel):
    """
    A run's record, once it is over, which :attr:`InterviewSession.result` saves and the submit tool receives.

    Only what the mode has is set.
    """

    interview: str = Field(..., description="The Interview's name.")
    version: str = Field(..., description="The Interview's version, from its manifest.")
    mode: str = Field(..., description="The Interview's mode.")
    run: Optional[int] = Field(
        default=None,
        description=(
            "The id of the run, or null for a run that ended in the prompt that started it, e.g. a triage whose first "
            "step is an outcome: the worker saves a run once its first prompt has ended."
        ),
    )
    user: str = Field(
        default="",
        description=(
            "The hash that stands for a signed-in user on the LLMClient, or empty for an anonymous session and an "
            "anonymous poll."
        ),
    )
    answers: list[InterviewRecordAnswer] = Field(default_factory=list, description="The answers, in order.")
    order: Optional[InterviewRecordOrder] = Field(default=None, description="An order's lines and total.")
    outcome: str = Field(default="", description="The name of a triage's outcome step.")
    route: str = Field(default="", description="The route of a triage's outcome.")
    signature: Optional[InterviewRecordSignature] = Field(default=None, description="An attestation's signature.")
    failures: list[InterviewRecordFailure] = Field(default_factory=list, description="A checklist's failed checks.")
    submission: Optional[InterviewRecordSubmission] = Field(default=None, description="What the submit tool said.")


__all__ = [
    "InterviewRecordCharge",
    "InterviewRecordModel",
    "InterviewRecordAnswer",
    "InterviewRecordModifier",
    "InterviewRecordOrderLine",
    "InterviewRecordOrder",
    "InterviewRecordSignature",
    "InterviewRecordFailure",
    "InterviewRecordSubmission",
    "InterviewRecord",
]
