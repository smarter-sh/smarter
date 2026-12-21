"""
What the modes besides survey and quiz add to a run: an order's lines and total, the confirmation that an order or a.

booking asks for, a field's checked value, a check's result, an attestation's signature, a poll's totals, and the
run's record, which Smarter saves and sends to the Interview's ``submit.tool``.

Like :mod:`smarter.apps.interview.engine`, this is plain logic. It reads the run's saved questions and answers, and
never calls the LLM. :class:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_modes.InterviewModesMixin`
uses it to run the modes in a chat.
"""

import json
import re
from datetime import date
from decimal import Decimal
from typing import Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from smarter.apps.catalog.cart import Cart, CartLine
from smarter.apps.interview.engine import steps_of
from smarter.apps.interview.manifest.enum import (
    SAMInterviewCheckResult,
    SAMInterviewFieldFormat,
    SAMInterviewMode,
    SAMInterviewShowResults,
    SAMInterviewStepType,
)
from smarter.apps.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
)
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import Interview, InterviewSession
from smarter.apps.prompt.models import ContentChoice, ContentChoiceAnswer

CONFIRM = "Confirm"
"""The option that confirms an order or a booking."""

CHANGE = "Change"
"""The option that goes back to the first step, to change an order or a booking."""

SKIP_WORD = "skip"
"""What a person says to skip a field that isn't required."""

CHECK_RESULTS = (
    SAMInterviewCheckResult.PASS.value,
    SAMInterviewCheckResult.FAIL.value,
    SAMInterviewCheckResult.NA.value,
)
"""A check's results, in the order of its options: see :data:`smarter.apps.interview.steps.CHECK_TITLES`."""

CHECK_WORDS = {
    "pass": SAMInterviewCheckResult.PASS.value,
    "fail": SAMInterviewCheckResult.FAIL.value,
    "na": SAMInterviewCheckResult.NA.value,
    "n/a": SAMInterviewCheckResult.NA.value,
    "doesn't apply": SAMInterviewCheckResult.NA.value,
}
"""The words that answer a check, in a chat that doesn't show its buttons."""

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
"""An email address: something, an @, then a domain with a dot in it."""

PHONE_PATTERN = re.compile(r"\+?[0-9][0-9 ()./-]{5,22}[0-9]")
"""A phone number: digits, spaces, parentheses, dots, slashes and dashes, with an optional + in front."""

ATTEST_MIN_NAME_LENGTH = 3
"""The fewest characters of the full name that signs an attestation."""

REJECTED = "rejected"
"""The status in a submit tool's result that says that it refused the record."""


class InterviewRecordModel(BaseModel):
    """The base of the run's record: its JSON uses the models' field names, and nothing else."""

    model_config = ConfigDict(extra="forbid")


class InterviewRecordAnswer(InterviewRecordModel):
    """The answer to one step."""

    step: str = Field(..., description="The step's name.")
    question: str = Field(..., description="The question, as the person saw it.")
    picks: list[str] = Field(default_factory=list, description="The titles of the options that the person picked.")
    other: str = Field(default="", description="What the person wrote: a field's value, a note or a signature.")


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


class InterviewRecordOrder(InterviewRecordModel):
    """An order's lines and total, in decimals, which the record's JSON writes as strings."""

    currency: str = Field(..., description="The ISO 4217 code of the prices' currency.")
    catalog: str = Field(default="", description="The name of the Catalog that the order was taken from, or empty.")
    lines: list[InterviewRecordOrderLine] = Field(default_factory=list, description="The items.")
    total: Decimal = Field(..., description="The sum of the lines' totals.")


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
    run: int = Field(..., description="The id of the run.")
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


def confirm_step(question: str) -> SAMInterviewSpecStep:
    """
    Return the step that asks a person to confirm an order or a booking.

    :param question: What it asks: the order and its total, or the booking.
    :returns: The step, a multiple choice of :data:`CONFIRM` and :data:`CHANGE`.
    """
    step = SAMInterviewSpecStep.model_construct(
        name=CONFIRM_STEP,
        type=SAMInterviewStepType.MULTIPLE_CHOICE.value,
        prompt=question,
        options=[CONFIRM, CHANGE],
        next=[],
    )
    return step


def is_skipped(step: SAMInterviewSpecStep, text: str) -> bool:
    """
    Return whether a person skips a field.

    :param step: A field.
    :param text: Their answer.
    :returns: True if the field isn't required, and they said :data:`SKIP_WORD`, or nothing.
    """
    if step.is_required:
        return False
    words = text.strip().casefold()
    return words in ("", SKIP_WORD)


def field_error(step: SAMInterviewSpecStep, text: str) -> str:
    """
    Return what is wrong with the answer to a field.

    :param step: A field.
    :param text: The person's answer.
    :returns: What the person should fix, as a sentence for them, or empty if the answer fits.
    """
    if is_skipped(step, text):
        return ""
    value = text.strip()
    if not value:
        return "Please answer the question."
    field_format = step.field_format
    error = ""
    if field_format == SAMInterviewFieldFormat.EMAIL.value and not EMAIL_PATTERN.fullmatch(value):
        error = "Please answer with an email address, e.g. name@example.com."
    elif field_format == SAMInterviewFieldFormat.PHONE.value and not PHONE_PATTERN.fullmatch(value):
        error = "Please answer with a phone number."
    elif field_format == SAMInterviewFieldFormat.DATE.value:
        error = date_error(value)
    elif field_format == SAMInterviewFieldFormat.NUMBER.value:
        error = number_error(step, value)
    elif field_format == SAMInterviewFieldFormat.URL.value:
        error = url_error(value)
    if error:
        return error
    if step.pattern and not re.fullmatch(step.pattern, value):
        return "Please check the format of your answer."
    return ""


def date_error(value: str) -> str:
    """
    Return what is wrong with a date.

    :param value: The answer.
    :returns: What to fix, or empty for a date written as year-month-day, e.g. 2026-12-20.
    """
    try:
        date.fromisoformat(value)
    except ValueError:
        return "Please answer with a date, as year-month-day, e.g. 2026-12-20."
    return ""


def number_error(step: SAMInterviewSpecStep, value: str) -> str:
    """
    Return what is wrong with a number.

    :param step: A field whose format is number.
    :param value: The answer.
    :returns: What to fix, or empty for a number between the field's minValue and maxValue.
    """
    try:
        number = float(value)
    except ValueError:
        return "Please answer with a number."
    if step.minValue is not None and number < step.minValue:
        return f"Please answer with a number of at least {format_number(step.minValue)}."
    if step.maxValue is not None and number > step.maxValue:
        return f"Please answer with a number of at most {format_number(step.maxValue)}."
    return ""


def url_error(value: str) -> str:
    """
    Return what is wrong with a url.

    :param value: The answer.
    :returns: What to fix, or empty for an http or https url with a host.
    """
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Please answer with a web address, e.g. https://example.com."
    return ""


def format_number(number: float) -> str:
    """
    Return a number as a person writes it: 3 rather than 3.0.

    :param number: The number.
    :returns: The text.
    """
    if number == int(number):
        return str(int(number))
    return str(number)


def check_result(picks: list[int]) -> str:
    """
    Return a check's result.

    :param picks: The answer's picks: one of 1, 2 and 3.
    :returns: ``pass``, ``fail`` or ``na``.
    """
    return CHECK_RESULTS[picks[0] - 1]


def check_error(picks: list[int], other: str) -> str:
    """
    Return what is wrong with the answer to a check.

    :param picks: The answer's picks.
    :param other: The person's note.
    :returns: What to fix, or empty if the answer picks one result, and a failure has a note.
    """
    if len(picks) != 1:
        return "Please pick one: pass, fail or doesn't apply."
    if check_result(picks) == SAMInterviewCheckResult.FAIL.value and not other.strip():
        return "Please say what is wrong."
    return ""


def check_answer_from_words(words: str) -> Optional[tuple[list[int], str]]:
    """
    Read the answer to a check from a person's words, e.g. "fail: the latch is broken".

    :param words: Their message, without the whitespace around it.
    :returns: The picks and the note, or None if the words don't start with a result or its number.
    """
    folded = words.casefold()
    for word, result in CHECK_WORDS.items():
        if folded.startswith(word):
            note = words[len(word) :].strip(" :-,.")
            number = CHECK_RESULTS.index(result) + 1
            return [number], note
    first = folded[:1]
    if first in ("1", "2", "3"):
        note = words[1:].strip(" :-,.")
        return [int(first)], note
    return None


def attest_error(text: str) -> str:
    """
    Return what is wrong with the name that signs an attestation.

    :param text: The person's answer.
    :returns: What to fix, or empty for a name of at least :data:`ATTEST_MIN_NAME_LENGTH` characters.
    """
    if len(text.strip()) < ATTEST_MIN_NAME_LENGTH:
        return "To agree, please type your full name."
    return ""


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
    :returns: Its lines, from its cart and from every step whose options have prices, and its total.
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
    return order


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
    :returns: Its lines and total, in Markdown.
    """
    lines = []
    for line in order.lines:
        lines.append(f"- {line.quantity} × {line_description(line)}: {format_money(line.total, order.currency)}")
    if not lines:
        lines.append("- Nothing")
    lines.append("")
    lines.append(f"Total: {format_money(order.total, order.currency)}")
    text = "\n".join(lines)
    return text


def confirmation_question(run: InterviewSession) -> str:
    """
    Return what the confirmation of an order or a booking asks.

    :param run: The run.
    :returns: The question, with the order and its total, or the answers that make the booking.
    """
    if run.interview.mode == SAMInterviewMode.ORDER.value:
        order = order_of(run)
        return f"Your order:\n\n{order_text(order)}\n\nWould you like to place it?"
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


def latest_answers(run: InterviewSession) -> dict[str, ContentChoiceAnswer]:
    """
    Return the last answer to each step of a run: an order that a person changed has its new answers.

    :param run: The run.
    :returns: The answers, by step.
    """
    answers: dict[str, ContentChoiceAnswer] = {}
    rows = ContentChoice.objects.filter(interview_session=run, answer__isnull=False).select_related("answer")
    for row in rows.order_by("id"):
        if row.step == CONFIRM_STEP:
            continue
        # the related name of ContentChoiceAnswer.content_choice, which select_related() fetched.
        answer: ContentChoiceAnswer = getattr(row, "answer")
        answers[row.step] = answer
    return answers


def record_answers(run: InterviewSession) -> list[InterviewRecordAnswer]:
    """
    Return the last answer to each step of a run, in the order that the person answered them.

    :param run: The run.
    :returns: The answers.
    """
    latest = latest_answers(run)
    answers = []
    for name, answer in latest.items():
        row = answer.content_choice
        picks = []
        for number in answer.picks:
            option = row.options[number - 1]
            picks.append(option.get("title") or f"option {number}")
        answers.append(InterviewRecordAnswer(step=name, question=row.question, picks=picks, other=answer.other))
    return answers


def run_record(run: InterviewSession, outcome: Optional[SAMInterviewSpecStep] = None) -> InterviewRecord:
    """
    Return a run's record.

    :param run: The run, which is over.
    :param outcome: A triage's outcome step, which ended it.
    :returns: The record.
    """
    interview = run.interview
    user = run.prompt.end_user or ""
    if interview.poll_settings.get("anonymous"):
        user = ""
    record = InterviewRecord(
        interview=interview.name,
        version=interview.version or "",
        mode=interview.mode,
        run=run.pk,
        user=user,
        answers=record_answers(run),
    )
    if interview.mode == SAMInterviewMode.ORDER.value:
        record.order = order_of(run)
    if outcome is not None:
        record.outcome = outcome.name
        record.route = outcome.route or ""
    if interview.mode == SAMInterviewMode.ATTESTATION.value:
        record.signature = signature_of(run)
    if interview.mode == SAMInterviewMode.CHECKLIST.value:
        record.failures = failures_of(run)
    return record


def signature_of(run: InterviewSession) -> Optional[InterviewRecordSignature]:
    """
    Return the signature of an attestation's run.

    :param run: The run.
    :returns: The signature of its last attest step, or None if the person didn't sign.
    """
    types = step_types(run.interview)
    signature = None
    for name, answer in latest_answers(run).items():
        if types.get(name) != SAMInterviewStepType.ATTEST.value:
            continue
        signed_at = ""
        if answer.created_at is not None:
            signed_at = answer.created_at.isoformat()
        signature = InterviewRecordSignature(
            statement=answer.content_choice.question,
            name=answer.other.strip(),
            version=run.interview.version or "",
            signed_at=signed_at,
        )
    return signature


def failures_of(run: InterviewSession) -> list[InterviewRecordFailure]:
    """
    Return the checks of a checklist's run that failed.

    :param run: The run.
    :returns: The failures, with their notes.
    """
    types = step_types(run.interview)
    failures = []
    for name, answer in latest_answers(run).items():
        if types.get(name) != SAMInterviewStepType.CHECK.value:
            continue
        if check_result(answer.picks) != SAMInterviewCheckResult.FAIL.value:
            continue
        failure = InterviewRecordFailure(step=name, check=answer.content_choice.question, note=answer.other)
        failures.append(failure)
    return failures


def step_types(interview: Interview) -> dict[str, str]:
    """
    Return the type of each of an Interview's steps.

    :param interview: The Interview.
    :returns: The types, by step name.
    """
    types = {}
    for step in steps_of(interview):
        types[step.name] = step.type
    return types


def submission_of(tool: str, result: str) -> InterviewRecordSubmission:
    """
    Return what a submit tool's result says.

    A result that is a JSON object whose ``status`` is ``rejected`` refuses the record, for its ``reason``. Any other
    result accepts it.

    :param tool: The tool's name.
    :param result: The tool's result, as the LLM would read it.
    :returns: The submission.
    """
    parsed: JsonValue = result
    try:
        parsed = json.loads(result)
    except ValueError:
        parsed = result
    status = "accepted"
    reason = ""
    if isinstance(parsed, dict) and parsed.get("status") == REJECTED:
        status = REJECTED
        reason = str(parsed.get("reason") or "")
    submission = InterviewRecordSubmission(tool=tool, status=status, reason=reason, result=parsed)
    return submission


def submission_message(submission: InterviewRecordSubmission) -> str:
    """
    Return what a submit tool said to the person, e.g. an order's final price or a booking's reference.

    :param submission: The submission.
    :returns: The result's ``message``, if it is a JSON object with one, or empty.
    """
    result = submission.result
    if isinstance(result, dict):
        message = result.get("message")
        if isinstance(message, str):
            return message
    return ""


def has_voted(interview: Interview, llmclient_id: int, end_user: str) -> bool:
    """
    Return whether a signed-in person has voted in a poll already.

    An anonymous person votes once in each chat session, as their run is over once they have voted.

    :param interview: The poll.
    :param llmclient_id: The id of the LLMClient that holds it.
    :param end_user: The hash of the session's user, or empty for an anonymous session.
    :returns: True if the user finished a run of it on the LLMClient.
    """
    if not end_user:
        return False
    voted = InterviewSession.objects.filter(
        interview=interview,
        prompt__llmclient_id=llmclient_id,
        prompt__end_user=end_user,
        status=InterviewSession.Statuses.FINISHED,
    ).exists()
    return voted


def poll_totals(interview: Interview, step: str) -> list[tuple[str, int]]:
    """
    Return how often each option of a poll's step was picked, in every run of the poll.

    :param interview: The poll.
    :param step: The step's name.
    :returns: Each option's title and its votes, in the order of the options that the step showed last.
    """
    rows = ContentChoice.objects.filter(interview_session__interview=interview, step=step)
    latest = rows.order_by("-id").first()
    if latest is None:
        return []
    titles = []
    for option in latest.options:
        titles.append(str(option.get("title") or ""))
    votes = [0] * len(titles)
    answers = ContentChoiceAnswer.objects.filter(content_choice__in=rows)
    for answer in answers:
        for number in answer.picks:
            if 1 <= number <= len(votes):
                votes[number - 1] += 1
    totals = list(zip(titles, votes))
    return totals


def poll_totals_text(interview: Interview, step: SAMInterviewSpecStep) -> str:
    """
    Return the totals of a poll's step, in words.

    :param interview: The poll.
    :param step: The step.
    :returns: The question and each option's votes, in Markdown, or empty for a step without options.
    """
    totals = poll_totals(interview, step.name)
    if not totals:
        return ""
    lines = [f"Votes so far, for {step.prompt}", ""]
    for title, votes in totals:
        word = "vote" if votes == 1 else "votes"
        lines.append(f"- {title}: {votes} {word}")
    text = "\n".join(lines)
    return text


def shows_totals(interview: Interview, when: str) -> bool:
    """
    Return whether a poll shows its totals at a moment.

    :param interview: The Interview.
    :param when: ``afterVote`` or ``atEnd``.
    :returns: True for a poll whose ``showResults`` is that moment.
    """
    if interview.mode != SAMInterviewMode.POLL.value:
        return False
    show_results = interview.poll_settings.get("showResults") or SAMInterviewShowResults.AFTER_VOTE.value
    return show_results == when


__all__ = [
    "CHANGE",
    "CHECK_RESULTS",
    "CONFIRM",
    "CONFIRM_STEP",
    "InterviewRecord",
    "InterviewRecordAnswer",
    "InterviewRecordFailure",
    "InterviewRecordModifier",
    "InterviewRecordOrder",
    "InterviewRecordOrderLine",
    "InterviewRecordSignature",
    "InterviewRecordSubmission",
    "SKIP_WORD",
    "attest_error",
    "check_answer_from_words",
    "check_error",
    "check_result",
    "confirm_step",
    "confirmation_question",
    "failures_of",
    "field_error",
    "cart_line",
    "cart_of",
    "format_money",
    "line_description",
    "has_voted",
    "is_skipped",
    "order_lines",
    "order_of",
    "price_of",
    "order_text",
    "poll_totals",
    "poll_totals_text",
    "run_record",
    "shows_totals",
    "submission_message",
    "submission_of",
]
