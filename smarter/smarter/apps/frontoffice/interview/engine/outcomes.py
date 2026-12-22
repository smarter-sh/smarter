"""
What an answer earns: whether it was right, its points, and the words that the step's rules match.

Every answer becomes an :class:`Outcome`. A multiple choice or a pair earns its points when the person picked exactly
the right options (:func:`choice_outcome`), and a rating is its number (:func:`rating_outcome`). A quiz's written
answer earns the points that the LLM gave it against the rubric (:func:`graded_outcome`), which
:mod:`smarter.apps.frontoffice.interview.llm.grading` reads from the LLM's reply. :func:`add_correctness` adds the words
``correct`` and ``incorrect`` that a rule may name, and :func:`passed` decides whether a quiz's score passes.
"""

from dataclasses import dataclass, field
from typing import Optional

from smarter.apps.frontoffice.interview.engine.lookups import picked_options
from smarter.apps.frontoffice.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewStepType,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    DEFAULT_PASSING_SCORE,
)
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import Interview


@dataclass
class Outcome:
    """
    What an answer to a step means: the answers that the step's rules can name, and what it earned.

    :ivar answers: The option texts that the person picked, the rating as a string, ``both`` or ``neither`` for a
        pair, and ``correct`` or ``incorrect`` for a scored step.
    :ivar correct: Whether it earned all of the step's points, or None for a step that isn't scored.
    :ivar points: The points that it earned, or None for a step that isn't scored.
    """

    answers: list[str] = field(default_factory=list)
    correct: Optional[bool] = None
    points: Optional[float] = None


def choice_outcome(step: SAMInterviewSpecStep, picks: list[int], other: str) -> Outcome:
    """
    Return what an answer to a pair or a multiple choice step means.

    A multiple choice answer is right if it picks every option of ``correct`` and no other, and has no answer of the
    person's own.

    :param step: The step.
    :param picks: The numbers of the options that the person picked, from 1.
    :param other: The answer that the person wrote themselves, or empty.
    :returns: The outcome.
    """
    texts = picked_options(step, picks)
    outcome = Outcome(answers=list(texts))
    if step.type == SAMInterviewStepType.PAIR.value:
        if len(picks) == len(step.option_texts):
            outcome.answers = [SAMInterviewCondition.BOTH.value]
        elif not picks:
            outcome.answers = [SAMInterviewCondition.NEITHER.value]
    if step.correct:
        picked_the_right_ones = set(texts) == set(step.correct)
        is_correct = picked_the_right_ones and not other
        points = 0.0
        if is_correct:
            points = float(step.score)
        add_correctness(outcome, is_correct, points)
    return outcome


def rating_outcome(rating: int) -> Outcome:
    """
    Return what an answer to a rating step means.

    :param rating: The number that the person gave, from 1.
    :returns: The outcome, whose answer is the rating as a string.
    """
    outcome = Outcome(answers=[str(rating)])
    return outcome


def graded_outcome(step: SAMInterviewSpecStep, points: float) -> Outcome:
    """
    Return what an answer to a quiz's text step means, once the LLM graded it.

    :param step: The step.
    :param points: The points that the LLM gave it, from 0 to the step's.
    :returns: The outcome. The answer is right if it earned all of the step's points.
    """
    highest = float(step.score)
    earned = min(max(points, 0.0), highest)
    outcome = Outcome()
    add_correctness(outcome, earned == highest, earned)
    return outcome


def add_correctness(outcome: Outcome, is_correct: bool, points: float) -> None:
    """
    Record whether a scored answer is right, and what it earned.

    :param outcome: The outcome, to which ``correct`` or ``incorrect`` is added as an answer.
    :param is_correct: Whether the answer earned all of the step's points.
    :param points: The points that it earned.
    """
    outcome.correct = is_correct
    outcome.points = points
    if is_correct:
        outcome.answers.append(SAMInterviewCondition.CORRECT.value)
    else:
        outcome.answers.append(SAMInterviewCondition.INCORRECT.value)


def passed(interview: Interview, score: float, max_score: float) -> bool:
    """
    Return whether a score passes a quiz.

    :param interview: The quiz.
    :param score: The points that the person earned.
    :param max_score: The points of the steps that they were asked.
    :returns: True if the score is at least ``passingScore`` percent of the points. A quiz that asked nothing that is
        scored is passed.
    """
    if max_score <= 0:
        return True
    passing_score = interview.quiz_settings.get("passingScore", DEFAULT_PASSING_SCORE)
    percent = 100 * score / max_score
    return percent >= passing_score


__all__ = ["Outcome", "choice_outcome", "rating_outcome", "graded_outcome", "add_correctness", "passed"]
