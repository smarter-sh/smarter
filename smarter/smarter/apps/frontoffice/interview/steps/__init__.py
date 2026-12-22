"""
How the chat shows an Interview's steps, and reads the person's answers to them.

Each step that the chat shows is saved as a :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` of the run's
:class:`~smarter.apps.frontoffice.interview.models.InterviewSession`, and its answer as the question's
:class:`~smarter.apps.backoffice.prompt.models.ContentChoiceAnswer`, as the LLM's own questions are. A chat that can display
questions (see :mod:`smarter.apps.backoffice.prompt.content_choices`) answers with the options' numbers. Any other chat, e.g. the
cli, sends the person's words, which :func:`answer_from_text` reads.

The harness that runs the steps in a prompt is
:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interviews`.

Its modules:

- :mod:`~smarter.apps.frontoffice.interview.steps.const`: the words shown with the steps, and each type's kind of question.
- :mod:`~smarter.apps.frontoffice.interview.steps.questions`: each step as a question that the chat displays.
- :mod:`~smarter.apps.frontoffice.interview.steps.texts`: the text of the message that shows a step.
- :mod:`~smarter.apps.frontoffice.interview.steps.answers`: reading, checking and saying back the person's answers.
- :mod:`~smarter.apps.frontoffice.interview.steps.results`: a quiz's feedback and score, and the message that ends a run.
- :mod:`~smarter.apps.frontoffice.interview.steps.progress`: how far a person is through a run.

Every public name is imported here too, so that callers import from ``smarter.apps.frontoffice.interview.steps``.
"""

from smarter.apps.frontoffice.interview.steps.answers import (
    answer_for_llm,
    answer_from_text,
    answer_summary,
    check_step_answer,
    items_from_words,
    pair_lines,
    picks_from_words,
)
from smarter.apps.frontoffice.interview.steps.const import (
    CART_HINT_TEXT,
    CHECK_OUT_TITLE,
    CHECK_TITLES,
    CLOSING_TEXTS,
    FORMAT_HINTS,
    KINDS,
    PICK_AN_OPTION_TEXT,
    WRITTEN_TYPES,
)
from smarter.apps.frontoffice.interview.steps.progress import (
    cart_progress,
    progress_of,
)
from smarter.apps.frontoffice.interview.steps.questions import (
    QuestionShape,
    content_choice_for,
    multiple_choice_shape,
    shape_of,
    step_as_shown,
)
from smarter.apps.frontoffice.interview.steps.results import (
    answers_review,
    attempts_left,
    feedback_text,
    format_points,
    result_text,
    review_item,
    score_of,
)
from smarter.apps.frontoffice.interview.steps.texts import (
    answer_hints,
    field_text,
    format_hint,
    order_options_text,
    step_text,
)

__all__ = [
    "CART_HINT_TEXT",
    "CHECK_OUT_TITLE",
    "CHECK_TITLES",
    "CLOSING_TEXTS",
    "FORMAT_HINTS",
    "KINDS",
    "PICK_AN_OPTION_TEXT",
    "QuestionShape",
    "WRITTEN_TYPES",
    "answer_for_llm",
    "answer_from_text",
    "answer_hints",
    "answer_summary",
    "answers_review",
    "attempts_left",
    "cart_progress",
    "check_step_answer",
    "content_choice_for",
    "feedback_text",
    "field_text",
    "format_hint",
    "format_points",
    "items_from_words",
    "multiple_choice_shape",
    "order_options_text",
    "pair_lines",
    "picks_from_words",
    "progress_of",
    "result_text",
    "review_item",
    "score_of",
    "shape_of",
    "step_as_shown",
    "step_text",
]
