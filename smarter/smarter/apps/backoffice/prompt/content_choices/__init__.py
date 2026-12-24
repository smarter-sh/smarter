"""
The LLM's questions that have options to pick from: a pair of things to compare, or a multiple choice question.

The LLM decides during a conversation to ask one, by calling a tool that Smarter itself provides,
:data:`OFFER_PAIR` or :data:`ASK_MULTIPLE_CHOICE`, which no code answers: the person does. So the prompt pauses, as it
does for a tool call that needs the person's confirmation, and its response carries the question
(:class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiContentChoice`). The session's next prompt answers it
(:class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiContentChoiceAnswer`), or skips it with another message.

Only a client that can display the questions is asked any. It says so with
:data:`~smarter.apps.backoffice.prompt.contract.const.CONTENT_CHOICES_CAPABILITY` in its ``X-Smarter-Capabilities`` header, which
the prompt api passes on with :func:`content_choices_context`. For any other client, e.g. a Slack bot or the cli, the
LLM isn't offered the tools, and asks in plain text.

This package holds the tools and the rules of their questions and answers. The harness pauses and continues the prompt:
see :mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.content_choices`.

The package's modules:

- :mod:`~smarter.apps.backoffice.prompt.content_choices.const`: the tools' names, and the texts that the LLM reads.
- :mod:`~smarter.apps.backoffice.prompt.content_choices.context`: :func:`content_choices_context` and :func:`content_choices_shown`.
- :mod:`~smarter.apps.backoffice.prompt.content_choices.tools`: :func:`pair_tool`, :func:`multiple_choice_tool` and :func:`content_choice_of`.
- :mod:`~smarter.apps.backoffice.prompt.content_choices.saved`: :func:`content_choice_from_model` and :func:`public_option`.
- :mod:`~smarter.apps.backoffice.prompt.content_choices.answers`: :func:`check_answer`, :func:`check_no_opinion` and :func:`answer_text`.
"""

from .answers import (
    answer_text,
    check_answer,
    check_no_opinion,
)
from .const import (
    ASK_MULTIPLE_CHOICE,
    CONTENT_CHOICE_FUNCTIONS,
    NOT_OFFERED_TEXT,
    OFFER_PAIR,
    ONE_QUESTION_TEXT,
    SKIPPED_TEXT,
    VARIANT_KEY,
)
from .context import (
    content_choices_context,
    content_choices_shown,
)
from .saved import (
    content_choice_from_model,
    public_option,
)
from .tools import (
    MultipleChoiceArguments,
    PairArguments,
    content_choice_of,
    multiple_choice_tool,
    pair_tool,
)

__all__ = [
    "MultipleChoiceArguments",
    "PairArguments",
    "ASK_MULTIPLE_CHOICE",
    "CONTENT_CHOICE_FUNCTIONS",
    "NOT_OFFERED_TEXT",
    "OFFER_PAIR",
    "ONE_QUESTION_TEXT",
    "SKIPPED_TEXT",
    "VARIANT_KEY",
    "answer_text",
    "check_answer",
    "check_no_opinion",
    "content_choice_from_model",
    "content_choice_of",
    "content_choices_context",
    "content_choices_shown",
    "multiple_choice_tool",
    "pair_tool",
    "public_option",
]
