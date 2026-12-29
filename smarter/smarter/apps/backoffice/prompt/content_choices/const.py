"""
The names of the tools with which the LLM asks a question, and the texts that it reads about them.

The harness, the tools and the A/B tests' side-by-side pairs share them. The texts are written for the LLM, and the
person never sees them.
"""

from typing import Final

OFFER_PAIR: Final = "offer_pair"
"""The tool with which the LLM shows two things, and asks which one the person prefers."""

ASK_MULTIPLE_CHOICE: Final = "ask_multiple_choice"
"""The tool with which the LLM asks a question that has options to pick from."""

VARIANT_KEY: Final = "variant"
"""
The key of the variant of an A/B test that wrote one of a side-by-side pair's answers, in its ContentChoice's options.

The chat never sees it: see :func:`public_option`.
"""

CONTENT_CHOICE_FUNCTIONS: Final = frozenset({OFFER_PAIR, ASK_MULTIPLE_CHOICE})
"""The names of the tools that ask the person a question."""

SKIPPED_TEXT = (
    "The user didn't pick any of the options. They wrote the next message instead. Don't ask the question again unless "
    "the user wants to answer it."
)
"""What the LLM reads when the person sent a new message instead of an answer."""

ONE_QUESTION_TEXT = "This question was not shown, because the user is asked one question at a time. Ask it again later."
"""What the LLM reads for each question after the first that it asked at once."""

NOT_OFFERED_TEXT = "The user's chat can't show this question. Ask it in plain text."
"""What the LLM reads when it calls a tool that the prompt didn't offer it, e.g. one that it remembers."""

MAX_QUESTION_LENGTH = 2_000
"""The most characters of a question.

The options' limits are those of PromptChatApiContentChoiceOption.
"""


__all__ = [
    "ASK_MULTIPLE_CHOICE",
    "CONTENT_CHOICE_FUNCTIONS",
    "MAX_QUESTION_LENGTH",
    "NOT_OFFERED_TEXT",
    "OFFER_PAIR",
    "ONE_QUESTION_TEXT",
    "SKIPPED_TEXT",
    "VARIANT_KEY",
]
