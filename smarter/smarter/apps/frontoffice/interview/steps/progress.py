"""
How far a person is through a run, which the chat shows with the Interview.

:func:`progress_of` gives the Interview's name, mode and status, how many of its steps the person has answered and how
many there are, a quiz's deadline, and once it ends, its score and whether it passed, for the chat's progress bar. An order's cart step adds the cart (:func:`cart_progress`): its lines, each with its options and
price, and the subtotal, so that the chat shows what the person has ordered so far while the LLM takes the order.
"""

from typing import Optional

from django.db.models import Count

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiCart,
    PromptChatApiCartLine,
    PromptChatApiInterviewProgress,
)
from smarter.apps.backoffice.prompt.models import ContentChoice
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    CONFIRM_STEP,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import (
    cart_of,
)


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


__all__ = ["progress_of", "cart_progress"]
