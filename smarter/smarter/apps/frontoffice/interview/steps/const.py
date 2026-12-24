"""
The words that the chat shows with an Interview's steps, and the kinds of question that each step becomes.

Each type of step is shown as one kind of question (:data:`KINDS`): a pair, a multiple choice, a rating, or a text that
the person writes. A check's three options are :data:`CHECK_TITLES`, and a cart step's one option, which checks the
order out, is :data:`CHECK_OUT_TITLE`. The types whose answer is written rather than picked are
:data:`WRITTEN_TYPES`.

The rest are what Smarter says in words: what each format of field asks for (:data:`FORMAT_HINTS`), how a cart step
invites an order (:data:`CART_HINT_TEXT`), what a quiz says to a message that answers nothing
(:data:`PICK_AN_OPTION_TEXT`), and how each mode thanks the person at the end (:data:`CLOSING_TEXTS`). Each is a
whole sentence, or a phrase that one sentence completes, so that it reads well wherever it is shown.
"""

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceKind,
)
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewFieldFormat,
    SAMInterviewMode,
    SAMInterviewStepType,
)

KINDS: dict[str, PromptChatApiContentChoiceKind] = {
    SAMInterviewStepType.PAIR.value: "pair",
    SAMInterviewStepType.MULTIPLE_CHOICE.value: "multiple_choice",
    SAMInterviewStepType.RATING.value: "rating",
    SAMInterviewStepType.TEXT.value: "text",
    SAMInterviewStepType.CONTENT.value: "content",
    SAMInterviewStepType.FIELD.value: "text",
    SAMInterviewStepType.ATTEST.value: "text",
    SAMInterviewStepType.CHECK.value: "check",
    SAMInterviewStepType.OUTCOME.value: "content",
    SAMInterviewStepType.CART.value: "multiple_choice",
}
"""The kind of question that shows each type of step."""


CHECK_TITLES = ("Pass", "Fail", "Doesn't apply")
"""The options of a check, in the order of its results: pass, fail and na."""


WRITTEN_TYPES = (
    SAMInterviewStepType.TEXT.value,
    SAMInterviewStepType.FIELD.value,
    SAMInterviewStepType.ATTEST.value,
)
"""The types of step that the person answers in their own words."""


CHECK_OUT_TITLE = "Check out"
"""The one option of a cart step, which the person picks to check out."""


CART_HINT_TEXT = "Tell me what you'd like, and say when you're ready to check out."
"""What a cart step adds to its prompt, for a chat that doesn't show its button."""


PICK_AN_OPTION_TEXT = "Please answer the question: pick one of its options."
"""What a quiz says to a message that doesn't answer the step that waits."""


FORMAT_HINTS = {
    SAMInterviewFieldFormat.EMAIL.value: "an email address",
    SAMInterviewFieldFormat.PHONE.value: "a phone number",
    SAMInterviewFieldFormat.DATE.value: "a date, as year-month-day",
    SAMInterviewFieldFormat.NUMBER.value: "a number",
    SAMInterviewFieldFormat.URL.value: "a web address",
    SAMInterviewFieldFormat.ADDRESS.value: "a postal address, with the street, the city and the country",
    SAMInterviewFieldFormat.DATETIME.value: "a date and time, as year-month-day hour:minute",
}
"""What a field of each format asks for, in words."""


CLOSING_TEXTS = {
    SAMInterviewMode.SURVEY.value: "Thank you. That's the end of the survey.",
    SAMInterviewMode.POLL.value: "Thank you for voting.",
    SAMInterviewMode.ATTESTATION.value: "Thank you. Your attestation is recorded.",
    SAMInterviewMode.CHECKLIST.value: "Thank you. That's the end of the checklist.",
}
"""The first words of the message that ends a run of each mode but a quiz.

The others say "Thank you.".
"""


__all__ = [
    "KINDS",
    "CHECK_TITLES",
    "WRITTEN_TYPES",
    "CHECK_OUT_TITLE",
    "CART_HINT_TEXT",
    "PICK_AN_OPTION_TEXT",
    "FORMAT_HINTS",
    "CLOSING_TEXTS",
]
