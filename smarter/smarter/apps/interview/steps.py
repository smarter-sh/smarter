"""
How the chat shows an Interview's steps, and reads the person's answers to them.

Each step that the chat shows is saved as a :class:`~smarter.apps.prompt.models.ContentChoice` of the run's
:class:`~smarter.apps.interview.models.InterviewSession`, and its answer as the question's
:class:`~smarter.apps.prompt.models.ContentChoiceAnswer`, as the LLM's own questions are. A chat that can display
questions (see :mod:`smarter.apps.prompt.content_choices`) answers with the options' numbers. Any other chat, e.g. the
cli, sends the person's words, which :func:`answer_from_text` reads.

The harness that runs the steps in a prompt is
:mod:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interviews`.
"""

from dataclasses import dataclass, field
from typing import Optional

from django.db.models import Count, Sum

from smarter.apps.interview.engine import picked_options, steps_of
from smarter.apps.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewFieldFormat,
    SAMInterviewMode,
    SAMInterviewShowAnswers,
    SAMInterviewStepType,
)
from smarter.apps.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
    DEFAULT_CURRENCY,
    DEFAULT_PASSING_SCORE,
)
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import Interview, InterviewSession
from smarter.apps.interview.modes import (
    SKIP_WORD,
    cart_of,
    check_answer_from_words,
    check_result,
    format_money,
    price_of,
)
from smarter.apps.prompt.content_choices import check_answer
from smarter.apps.prompt.contract.models import (
    PromptChatApiCart,
    PromptChatApiCartLine,
    PromptChatApiContentChoice,
    PromptChatApiContentChoiceAnswer,
    PromptChatApiContentChoiceKind,
    PromptChatApiContentChoiceOption,
    PromptChatApiInterviewProgress,
)
from smarter.apps.prompt.models import ContentChoice
from smarter.common.exceptions import SmarterValueError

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


def content_choice_for(
    step: SAMInterviewSpecStep, message_id: str, currency: Optional[str] = None
) -> PromptChatApiContentChoice:
    """
    Return the question that shows a step.

    A pair's options are named Option 1 and Option 2, and show their text in full. A multiple choice's options are
    their text, and a rating's are its numbers. An order's items carry their price and how many of each the person
    may pick, and none is required. A content step, and an outcome, are answered with no picks, once the person has
    read them. A field, an attest step and a check's note are answered in the person's own words: a check's options
    are pass, fail and doesn't apply, of which the person picks one, and its note counts as a second pick.

    :param step: The step.
    :param message_id: The id of the message that shows it.
    :param currency: The currency of an order's prices.
    :returns: The question, which waits for its answer.
    """
    shape = shape_of(step, currency)
    choice = PromptChatApiContentChoice(
        smarter_message_id=message_id,
        kind=KINDS[step.type],
        question=step.prompt,
        options=shape.options,
        min_picks=shape.min_picks,
        max_picks=shape.max_picks,
        allow_other=shape.allow_other,
        scale=shape.scale,
        status="waiting",
    )
    return choice


@dataclass
class QuestionShape:
    """
    What a step's question offers, and how many of its options an answer picks.

    :ivar options: The options.
    :ivar min_picks: The fewest picks, counting an answer of the person's own.
    :ivar max_picks: The most picks, counting an answer of the person's own.
    :ivar allow_other: Whether the person may answer in their own words.
    :ivar scale: A rating's highest number, or None.
    """

    options: list[PromptChatApiContentChoiceOption] = field(default_factory=list)
    min_picks: int = 1
    max_picks: int = 1
    allow_other: bool = False
    scale: Optional[int] = None


def shape_of(step: SAMInterviewSpecStep, currency: Optional[str]) -> QuestionShape:
    """
    Return what a step's question offers.

    :param step: The step.
    :param currency: The currency of an order's prices.
    :returns: The shape: see :func:`content_choice_for`.
    """
    if step.type == SAMInterviewStepType.PAIR.value:
        shape = QuestionShape(min_picks=0, max_picks=2)
        for number, text in enumerate(step.option_texts, start=1):
            shape.options.append(PromptChatApiContentChoiceOption(title=f"Option {number}", content=text))
        return shape
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        return multiple_choice_shape(step, currency)
    if step.type == SAMInterviewStepType.CHECK.value:
        # a failure's note is the person's own answer.
        shape = QuestionShape(max_picks=2, allow_other=True)
        for title in CHECK_TITLES:
            shape.options.append(PromptChatApiContentChoiceOption(title=title))
        return shape
    if step.type == SAMInterviewStepType.RATING.value:
        # a rating's options are its numbers, so that its answer is checked and saved as a choice's.
        shape = QuestionShape(scale=step.highest_rating)
        for rating in range(1, step.highest_rating + 1):
            shape.options.append(PromptChatApiContentChoiceOption(title=str(rating)))
        return shape
    if step.type in WRITTEN_TYPES:
        return QuestionShape(allow_other=True)
    if step.type == SAMInterviewStepType.CART.value:
        # the person fills the cart by chatting with the LLM, and the one button checks it out.
        shape = QuestionShape()
        shape.options.append(PromptChatApiContentChoiceOption(title=CHECK_OUT_TITLE))
        return shape
    return QuestionShape(min_picks=0, max_picks=0)


def multiple_choice_shape(step: SAMInterviewSpecStep, currency: Optional[str]) -> QuestionShape:
    """
    Return what a multiple choice offers: an order's items carry their prices, and none of them is required.

    :param step: A multiple choice.
    :param currency: The currency of an order's prices.
    :returns: The shape.
    """
    if not step.has_prices:
        shape = QuestionShape(max_picks=step.most_picks, allow_other=step.allowOther)
        for text in step.option_texts:
            shape.options.append(PromptChatApiContentChoiceOption(title=text))
        return shape
    shape = QuestionShape(min_picks=0, max_picks=step.most_picks)
    for item in step.priced_options:
        option = PromptChatApiContentChoiceOption(
            title=item.text, price=item.price, currency=currency, max_quantity=item.maxQuantity
        )
        shape.options.append(option)
    return shape


def step_as_shown(step: SAMInterviewSpecStep, row: ContentChoice) -> SAMInterviewSpecStep:
    """
    Return a step as its question showed it, so that its answer is read against what the person saw.

    A step that the LLM filled in (``generate``) showed the LLM's options, or a content's text, which its question
    holds. Any other step showed what its manifest says.

    :param step: The step, as the manifest has it.
    :param row: The question that showed it.
    :returns: The step, with the options and the text that it showed, and without ``generate``.
    """
    if not step.generate:
        return step
    options = None
    if step.type == SAMInterviewStepType.PAIR.value:
        options = []
        for option in row.options:
            options.append(option["content"])
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        options = []
        for option in row.options:
            options.append(option["title"])
    shown = step.model_copy(update={"prompt": row.question, "options": options, "generate": None})
    return shown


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


FORMAT_HINTS = {
    SAMInterviewFieldFormat.EMAIL.value: "an email address",
    SAMInterviewFieldFormat.PHONE.value: "a phone number",
    SAMInterviewFieldFormat.DATE.value: "a date, as year-month-day",
    SAMInterviewFieldFormat.NUMBER.value: "a number",
    SAMInterviewFieldFormat.URL.value: "a web address",
}
"""What a field of each format asks for, in words."""


def field_text(step: SAMInterviewSpecStep) -> str:
    """
    Return the text of the message that shows a field.

    :param step: The field.
    :returns: Its prompt, and what kind of answer it takes, and how to skip it if it isn't required.
    """
    hints = []
    hint = FORMAT_HINTS.get(step.field_format)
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


def answer_from_text(
    step: SAMInterviewSpecStep, message_id: str, text: str
) -> Optional[PromptChatApiContentChoiceAnswer]:
    """
    Read the answer to a step from the person's words, for a chat that doesn't send the options' numbers.

    A text step's answer is the whole message, and a content step is answered by any message. A choice is an option's
    text, whatever its case, or else its number, and a pair is also answered with ``both`` or ``neither``. A rating is
    a number.

    :param step: The step that waits.
    :param message_id: The id of the message that shows it.
    :param text: The person's message.
    :returns: The answer, or None if the message doesn't answer the step.
    """
    words = text.strip()
    if step.type == SAMInterviewStepType.CART.value:
        # the LLM reads what the person wants, and fills the cart with its tools: see smarter.apps.interview.cart.
        return None
    if step.type in WRITTEN_TYPES:
        if not words:
            return None
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[], other=text)
    if step.type == SAMInterviewStepType.CHECK.value:
        checked = check_answer_from_words(words)
        if checked is None:
            return None
        result, note = checked
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=result, other=note)
    if step.type == SAMInterviewStepType.CONTENT.value:
        return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=[])
    picks: Optional[list[int]] = None
    if step.has_prices:
        picks = items_from_words(step, words)
    else:
        picks = picks_from_words(step, words.casefold())
    if picks is None:
        return None
    return PromptChatApiContentChoiceAnswer(smarter_message_id=message_id, picks=picks)


def items_from_words(step: SAMInterviewSpecStep, words: str) -> Optional[list[int]]:
    """
    Return the items of an order that a person's words name: their numbers, separated by commas or spaces.

    :param step: A multiple choice whose options have prices.
    :param words: The person's message, e.g. "1, 1, 2", or "none" for no item.
    :returns: The picks, or None if the words aren't numbers of its items.
    """
    if words.casefold() == "none":
        return []
    numbers = words.replace(",", " ").split()
    picks = []
    count = len(step.option_texts)
    for number in numbers:
        if not number.isdigit() or not 1 <= int(number) <= count:
            return None
        picks.append(int(number))
    if not picks:
        return None
    return picks


def picks_from_words(step: SAMInterviewSpecStep, words: str) -> Optional[list[int]]:
    """
    Return the picks that a person's words name.

    :param step: A pair, multiple choice or rating step.
    :param words: The person's message, case-folded, without the whitespace around it.
    :returns: The picks, or None if the words name none.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        if words.isdigit() and 1 <= int(words) <= step.highest_rating:
            return [int(words)]
        return None
    options = step.option_texts
    if step.type == SAMInterviewStepType.PAIR.value:
        if words == SAMInterviewCondition.BOTH.value:
            return [1, 2]
        if words == SAMInterviewCondition.NEITHER.value:
            return []
    # an option's own text comes first, so that an option such as "3" is never read as option number 3.
    for number, option in enumerate(options, start=1):
        if option.casefold() == words:
            return [number]
    if words.isdigit() and 1 <= int(words) <= len(options):
        return [int(words)]
    return None


def check_step_answer(row: ContentChoice, answer: PromptChatApiContentChoiceAnswer) -> None:
    """
    Check that an answer fits the step that it answers.

    :param row: The step's question.
    :param answer: The answer.
    :raises SmarterValueError: If it doesn't fit, e.g. a rating out of the scale, or an empty text.
    """
    if row.kind == ContentChoice.Kinds.TEXT:
        if answer.picks or not answer.other.strip():
            raise SmarterValueError("The answer to this question is the person's own words, in other.")
        return
    if row.kind == ContentChoice.Kinds.CONTENT:
        if answer.picks or answer.other:
            raise SmarterValueError("This step asks nothing, so its answer has no picks.")
        return
    check_answer(row, answer)


def answer_for_llm(step: SAMInterviewSpecStep, picks: list[int], other: str) -> str:
    """
    Return the person's answer to a step in words, for the LLM, which sees neither the options nor the buttons.

    The person's message says only what the chat sent, e.g. "Option 1" for a pair. This says what that was, so that
    the LLM can use the answer later: in a step that it fills in, and in the chat after the Interview.

    :param step: The step, as it was shown.
    :param picks: The answer's picks.
    :param other: The answer of the person's own, if any.
    :returns: The text, or empty for a step whose answer is the person's message itself: a content or a text step.
    """
    lines = [f'The user answered step {step.name} of the Interview, "{step.prompt}".']
    if step.type == SAMInterviewStepType.PAIR.value:
        lines.extend(pair_lines(step, picks))
    elif step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        picked = picked_options(step, picks)
        if picked:
            lines.append(f"The user picked: {'; '.join(picked)}.")
        if other:
            lines.append("The user also wrote an answer of their own, which is their message.")
    elif step.type == SAMInterviewStepType.RATING.value:
        lines.append(f"The user's rating: {picks[0]} out of {step.highest_rating}.")
    elif step.type == SAMInterviewStepType.CHECK.value:
        lines.append(f"The result of the check: {check_result(picks)}.")
        if other:
            lines.append("The user's note on it is their message.")
    elif step.type == SAMInterviewStepType.CART.value:
        lines.append("The user checked out the cart. It can no longer be changed with the cart tools.")
    else:
        return ""
    text = "\n".join(lines)
    return text


def pair_lines(step: SAMInterviewSpecStep, picks: list[int]) -> list[str]:
    """
    Return a pair's options and the person's preference, for the LLM.

    :param step: The pair.
    :param picks: The answer's picks.
    :returns: The lines.
    """
    options = step.option_texts
    lines = []
    for number, option in enumerate(options, start=1):
        lines.append(f"Option {number}: {option}")
    if not picks:
        lines.append("The user likes neither option.")
    elif len(picks) == len(options):
        lines.append("The user likes both options.")
    else:
        lines.append(f"The user prefers option {picks[0]}.")
    return lines


def answer_summary(step: SAMInterviewSpecStep, picks: list[int], other: str) -> str:
    """
    Return the person's answer to a step, in words.

    :param step: The step.
    :param picks: The answer's picks.
    :param other: The answer of the person's own, if any.
    :returns: The answer.
    """
    if step.type == SAMInterviewStepType.RATING.value:
        return str(picks[0]) if picks else ""
    if step.type in WRITTEN_TYPES or step.type == SAMInterviewStepType.CONTENT.value:
        return other
    if step.type == SAMInterviewStepType.CHECK.value:
        result = check_result(picks)
        if other:
            return f"{result}: {other}"
        return result
    if step.type == SAMInterviewStepType.CART.value:
        return "checked out"
    texts = []
    if step.type == SAMInterviewStepType.MULTIPLE_CHOICE.value:
        texts = picked_options(step, picks)
    else:
        for number in picks:
            texts.append(f"option {number}")
    if other:
        texts.append(other)
    if not texts:
        return SAMInterviewCondition.NEITHER.value
    return ", ".join(texts)


def feedback_text(step: SAMInterviewSpecStep, correct: Optional[bool], points: Optional[float]) -> str:
    """
    Return what a quiz that shows the answers after each step says about an answer.

    :param step: The step.
    :param correct: Whether the answer earned all of the step's points, or None for a step that isn't scored.
    :param points: The points that it earned.
    :returns: The text, or empty for a step that isn't scored.
    """
    if correct is None:
        return ""
    if step.rubric:
        return f"That answer earned {format_points(points or 0)} of {step.score} points."
    if correct:
        return "That's right."
    right_answer = ", ".join(step.correct or [])
    return f"Not quite. The right answer is: {right_answer}."


def format_points(points: float) -> str:
    """
    Return points as a person writes them: 2 rather than 2.0.

    :param points: The points.
    :returns: The text.
    """
    if points == int(points):
        return str(int(points))
    return f"{points:.1f}"


def score_of(run: InterviewSession) -> tuple[float, float]:
    """
    Return the points that a run's answers earned, and the points of the scored steps that it showed.

    :param run: The run.
    :returns: The score, and the highest score that it could have had.
    """
    rows = ContentChoice.objects.filter(interview_session=run)
    earned = rows.aggregate(total=Sum("points"))["total"] or 0.0
    # a step that a quiz asked again, because a message didn't answer it, counts once.
    shown_steps = set(rows.values_list("step", flat=True))
    highest = 0.0
    for step in steps_of(run.interview):
        if step.name in shown_steps:
            highest += step.score
    return float(earned), highest


CLOSING_TEXTS = {
    SAMInterviewMode.SURVEY.value: "Thank you. That's the end of the survey.",
    SAMInterviewMode.POLL.value: "Thank you for voting.",
    SAMInterviewMode.ATTESTATION.value: "Thank you. Your attestation is recorded.",
    SAMInterviewMode.CHECKLIST.value: "Thank you. That's the end of the checklist.",
}
"""The first words of the message that ends a run of each mode but a quiz.

The others say "Thank you.".
"""


def result_text(run: InterviewSession) -> str:
    """
    Return the message that ends a run.

    A quiz's says the score and whether it passes, and, if the quiz shows them at the end, each scored answer and the
    right one. Every other mode's thanks the person: see :data:`CLOSING_TEXTS`, and what
    :meth:`~smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.interview_modes.InterviewModesMixin.result_lines`
    adds.

    :param run: The run, which is over.
    :returns: The text, in Markdown.
    """
    interview = run.interview
    if interview.mode != SAMInterviewMode.QUIZ.value:
        closing = CLOSING_TEXTS.get(interview.mode, "Thank you.")
        return closing
    lines = []
    if run.status == InterviewSession.Statuses.TIMED_OUT:
        lines.append("The time for this quiz is up.")
    score = run.score or 0.0
    max_score = run.max_score or 0.0
    passing_score = interview.quiz_settings.get("passingScore", DEFAULT_PASSING_SCORE)
    lines.append(f"You scored {format_points(score)} of {format_points(max_score)} points.")
    if run.passed:
        lines.append(f"You passed: the passing score is {passing_score}%.")
    else:
        lines.append(f"You didn't pass: the passing score is {passing_score}%.")
    if interview.quiz_settings.get("showAnswers") == SAMInterviewShowAnswers.AT_END.value:
        lines.append("")
        lines.extend(answers_review(run))
    text = "\n".join(lines)
    return text


def answers_review(run: InterviewSession) -> list[str]:
    """
    Return the lines that review a quiz's scored answers, with the right ones.

    :param run: The run.
    :returns: One line for each scored step that it showed, in order.
    """
    steps = {step.name: step for step in steps_of(run.interview)}
    # the last time that each step was shown, which is the one that was answered if any was: a quiz asks a step again
    # when a message doesn't answer it.
    last_rows: dict[str, ContentChoice] = {}
    rows = ContentChoice.objects.filter(interview_session=run).select_related("answer").order_by("id")
    for row in rows:
        last_rows[row.step] = row
    lines = []
    for row in last_rows.values():
        step = steps.get(row.step)
        if step is None or not step.is_scored:
            continue
        answer_row = getattr(row, "answer", None)
        given = "no answer"
        if answer_row is not None:
            given = answer_summary(step, answer_row.picks, answer_row.other)
        notes = []
        if step.correct:
            notes.append(f"The right answer: {', '.join(step.correct)}.")
        if step.rubric:
            notes.append(f"Points: {format_points(row.points or 0)} of {step.score}.")
        item = review_item(step.prompt, given, notes)
        lines.append(item)
    return lines


def review_item(prompt: str, given: str, notes: list[str]) -> str:
    """
    Return one Markdown list item of a quiz's review: the question, the person's answer, and the notes on it.

    A question and an answer of one line each make one line, as in
    ``- What is 1 + 2? Your answer: 2. The right answer: 3.``. A question of several lines, e.g. one with a code
    block, puts the answer on a line of its own, and an answer of several lines, e.g. a function that the person
    wrote, goes in a code block, so that the chat shows it as they typed it. Markdown keeps a line in a list item
    only when it is indented, so every line after the first is indented by two spaces.

    :param prompt: The step's question.
    :param given: The person's answer, in words.
    :param notes: What to say after the answer, e.g. the right answer, or the points.
    :returns: The list item, whose lines are separated by newlines.
    """
    question = prompt.strip()
    answer = given.strip()
    note_text = " ".join(notes)
    if "\n" not in question and "\n" not in answer:
        line = f"- {question} Your answer: {answer}."
        if note_text:
            line += f" {note_text}"
        return line
    item_lines = [f"- {question}"]
    if "\n" in answer:
        # a fence of three backticks ends at the first line of three backticks, so an answer that holds such a line
        # gets a fence of four.
        fence = "```"
        if "```" in answer:
            fence = "````"
        item_lines.append("")
        item_lines.append("Your answer:")
        item_lines.append("")
        item_lines.append(fence)
        item_lines.extend(answer.split("\n"))
        item_lines.append(fence)
        if note_text:
            item_lines.append("")
            item_lines.append(note_text)
    else:
        item_lines.append("")
        answer_line = f"Your answer: {answer}."
        if note_text:
            answer_line += f" {note_text}"
        item_lines.append(answer_line)
    text_lines = "\n".join(item_lines).split("\n")
    indented = [text_lines[0]]
    for text_line in text_lines[1:]:
        if text_line:
            indented.append(f"  {text_line}")
        else:
            indented.append("")
    item = "\n".join(indented)
    return item


def progress_of(run: InterviewSession) -> PromptChatApiInterviewProgress:
    """
    Return how far a person is through a run, for the chat's progress bar.

    :param run: The run.
    :returns: The progress.
    """
    rows = ContentChoice.objects.filter(interview_session=run, answer__isnull=False)
    # the confirmation of an order or a booking is Smarter's step, which the manifest's count of steps leaves out, and
    # a step that the person answered again, after they chose to change an order, counts once.
    answered = rows.exclude(step=CONFIRM_STEP).aggregate(count=Count("step", distinct=True))
    deadline = run.deadline.isoformat() if run.deadline else None
    progress = PromptChatApiInterviewProgress(
        name=run.interview.name,
        mode=run.interview.mode,  # type: ignore[arg-type]
        status=run.status,  # type: ignore[arg-type]
        answered=answered["count"],
        steps=len(run.interview.steps),
        deadline=deadline,
        score=run.score,
        max_score=run.max_score,
        passed=run.passed,
        cart=cart_progress(run),
    )
    return progress


def cart_progress(run: InterviewSession) -> Optional[PromptChatApiCart]:
    """
    Return a run's cart, for the chat.

    :param run: The run.
    :returns: Its cart, with each line's options as text and its amounts as decimal strings, or None if the person
        hasn't reached the cart step.
    """
    cart = cart_of(run)
    if cart is None:
        return None
    lines = []
    for line in cart.lines:
        options = []
        for modifier in line.modifiers:
            for option in modifier.options:
                options.append(f"{modifier.name}: {option.name}")
        chat_line = PromptChatApiCartLine(
            line_id=line.lineId,
            item_id=line.itemId,
            name=line.name,
            quantity=line.quantity,
            options=options,
            removals=list(line.removals),
            note=line.note,
            unit_price=str(line.unitPrice),
            total=str(line.total),
        )
        lines.append(chat_line)
    chat_cart = PromptChatApiCart(currency=cart.currency, lines=lines, subtotal=str(cart.subtotal))
    return chat_cart


def attempts_left(interview: Interview, llmclient_id: int, end_user: str) -> bool:
    """
    Return whether a person may start a quiz again.

    Only a known user is counted. An anonymous person may start it in every chat session: see
    https://github.com/smarter-sh/smarter/issues/1320.

    :param interview: The Interview.
    :param llmclient_id: The id of the LLMClient that holds it.
    :param end_user: The hash of the session's user, or empty for an anonymous session.
    :returns: False if a quiz with ``maxAttempts`` was taken that often by the user.
    """
    max_attempts = interview.quiz_settings.get("maxAttempts")
    if not max_attempts or not end_user:
        return True
    taken = InterviewSession.objects.filter(
        interview=interview, prompt__llmclient_id=llmclient_id, prompt__end_user=end_user
    ).count()
    return taken < max_attempts


__all__ = [
    "CART_HINT_TEXT",
    "CHECK_OUT_TITLE",
    "CHECK_TITLES",
    "CLOSING_TEXTS",
    "QuestionShape",
    "FORMAT_HINTS",
    "KINDS",
    "WRITTEN_TYPES",
    "PICK_AN_OPTION_TEXT",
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
    "format_points",
    "items_from_words",
    "multiple_choice_shape",
    "order_options_text",
    "pair_lines",
    "picks_from_words",
    "progress_of",
    "result_text",
    "score_of",
    "shape_of",
    "step_as_shown",
    "step_text",
]
