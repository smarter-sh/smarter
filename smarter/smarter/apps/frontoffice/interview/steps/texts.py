"""
The text of the message that shows a step.

A chat that displays questions shows a step's options as buttons, and the message needs only the step's prompt. Any
other chat, e.g. the cli, shows text alone, so :func:`step_text` adds what the buttons would have shown: the options,
numbered, and how to answer (:func:`answer_hints`), an order's items with their prices (:func:`order_options_text`),
and for a field what kind of answer it takes and how to skip it (:func:`field_text`).

A field's hint comes from its format (:func:`format_hint`). A date and time also names the time zone in which Smarter
reads it, because "18:30" means a different moment in every time zone.
"""

from smarter.apps.frontoffice.interview.formats.datetimes import zone_of
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewFieldFormat,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    DEFAULT_CURRENCY,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.modes import (
    SKIP_WORD,
    format_money,
    price_of,
)
from smarter.apps.frontoffice.interview.steps.const import (
    CART_HINT_TEXT,
    CHECK_TITLES,
    FORMAT_HINTS,
)


def step_text(step: SAMInterviewSpecStep, shown: bool, currency: str = DEFAULT_CURRENCY) -> str:
    """
    Return the text of the message that shows a step.

    A field says what kind of answer it takes, and an attest step how to sign it, whether the chat displays the
    question's options or not.

    :param step: The step.
    :param shown: Whether the chat displays the question's options itself. Otherwise the text lists them, numbered, or
        says how to answer.
    :param currency: The currency of an order's prices.
    :returns: The text, in Markdown.
    """
    if step.type == SAMInterviewStepType.FIELD.value:
        return field_text(step)
    if step.type == SAMInterviewStepType.ATTEST.value:
        return f"{step.prompt}\n\nTo agree, type your full name."
    if shown:
        return step.prompt
    lines = [step.prompt, ""]
    if step.has_prices:
        lines.extend(order_options_text(step, currency))
    else:
        lines.extend(answer_hints(step))
    text = "\n".join(lines).strip()
    return text


def answer_hints(step: SAMInterviewSpecStep) -> list[str]:
    """
    Return the lines that list a step's options and say how to answer, for a chat that doesn't show its buttons.

    :param step: The step.
    :returns: The lines.
    """
    lines = []
    if step.type in (SAMInterviewStepType.PAIR.value, SAMInterviewStepType.MULTIPLE_CHOICE.value):
        for number, option in enumerate(step.option_texts, start=1):
            lines.append(f"{number}. {option}")
    if step.type == SAMInterviewStepType.CHECK.value:
        for number, title in enumerate(CHECK_TITLES, start=1):
            lines.append(f"{number}. {title}")
        lines.append("")
        lines.append("If it fails, say what is wrong after the word fail.")
    if step.type == SAMInterviewStepType.PAIR.value:
        lines.append("")
        lines.append("Answer with the number of the one that you prefer, both or neither.")
    if step.type == SAMInterviewStepType.RATING.value:
        lines.append(f"Answer with a number from 1 to {step.highest_rating}.")
    if step.type == SAMInterviewStepType.CONTENT.value:
        lines.append("Send any message to continue.")
    if step.type == SAMInterviewStepType.CART.value:
        lines.append(CART_HINT_TEXT)
    return lines


def format_hint(step: SAMInterviewSpecStep) -> str:
    """
    Return what a field asks for, in words.

    :param step: The field.
    :returns: Its format's hint, from :data:`~smarter.apps.frontoffice.interview.steps.const.FORMAT_HINTS`, and for a date and time, the time zone in which Smarter
        reads it, e.g. "a date and time, as year-month-day hour:minute, in the time zone America/Toronto". Empty
        for a text field.
    """
    hint = FORMAT_HINTS.get(step.field_format, "")
    if step.field_format == SAMInterviewFieldFormat.DATETIME.value:
        zone = zone_of(step)
        hint = f"{hint}, in the time zone {zone.key}"
    return hint


def field_text(step: SAMInterviewSpecStep) -> str:
    """
    Return the text of the message that shows a field.

    :param step: The field.
    :returns: Its prompt, and what kind of answer it takes, and how to skip it if it isn't required.
    """
    hints = []
    hint = format_hint(step)
    if hint:
        hints.append(f"Answer with {hint}.")
    if not step.is_required:
        hints.append(f"Say {SKIP_WORD} to skip it.")
    if not hints:
        return step.prompt
    text = f"{step.prompt}\n\n{' '.join(hints)}"
    return text


def order_options_text(step: SAMInterviewSpecStep, currency: str) -> list[str]:
    """
    Return the lines that list an order's items, for a chat that doesn't show the buttons.

    :param step: A multiple choice whose options have prices.
    :param currency: The prices' currency.
    :returns: The numbered items, with their prices, and how to order several.
    """
    lines = []
    for number, option in enumerate(step.priced_options, start=1):
        line = f"{number}. {option.text}"
        if option.price is not None:
            line = f"{line}: {format_money(price_of(option.price), currency)}"
        if option.quantity_limit > 1:
            line = f"{line} (up to {option.quantity_limit})"
        lines.append(line)
    lines.append("")
    lines.append("Answer with the numbers of the items, once for each one that you want, e.g. 1, 1, 2.")
    return lines


__all__ = ["step_text", "answer_hints", "format_hint", "field_text", "order_options_text"]
