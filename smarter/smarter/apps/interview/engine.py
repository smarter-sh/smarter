"""
The rules that run an Interview: which step comes first, what an answer earns, and which step follows it.

Smarter runs an Interview itself, step by step, without the LLM. The LLM only grades the answers to a quiz's ``text``
steps against their rubric, which :mod:`smarter.apps.interview.grading` does. Everything here is plain logic over an
:class:`~smarter.apps.interview.models.Interview`'s steps, with no database access, so that it is easy to test.
"""

from dataclasses import dataclass, field
from typing import Optional

from smarter.apps.interview.manifest.enum import (
    SAMInterviewCondition,
    SAMInterviewStepType,
)
from smarter.apps.interview.manifest.models.interview.const import (
    DEFAULT_PASSING_SCORE,
    END,
)
from smarter.apps.interview.manifest.models.interview.spec import (
    SAMInterviewSpecRule,
    SAMInterviewSpecStep,
)
from smarter.apps.interview.models import Interview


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


def steps_of(interview: Interview) -> list[SAMInterviewSpecStep]:
    """
    Return an Interview's steps, in the order of its manifest.

    :param interview: The Interview.
    :returns: The steps, validated as the manifest's models.
    """
    steps = []
    for stored_step in interview.steps:
        step = SAMInterviewSpecStep.model_validate(stored_step)
        steps.append(step)
    return steps


def step_named(interview: Interview, name: str) -> SAMInterviewSpecStep:
    """
    Return one of an Interview's steps.

    :param interview: The Interview.
    :param name: The step's name.
    :returns: The step.
    :raises KeyError: If the Interview has no such step, e.g. because its manifest changed since the step was asked.
    """
    for step in steps_of(interview):
        if step.name == name:
            return step
    raise KeyError(name)


def first_step(interview: Interview) -> SAMInterviewSpecStep:
    """
    Return the step that an Interview starts with.

    :param interview: The Interview.
    :returns: The step that ``spec.start`` names, or the first one of the list.
    """
    if interview.start:
        return step_named(interview, interview.start)
    steps = steps_of(interview)
    return steps[0]


def picked_options(step: SAMInterviewSpecStep, picks: list[int]) -> list[str]:
    """
    Return the texts of the options that the person picked.

    :param step: A pair or a multiple choice step.
    :param picks: The numbers of the options, from 1.
    :returns: Their texts, in the order of the picks.
    """
    options = step.options or []
    texts = []
    for number in picks:
        texts.append(options[number - 1])
    return texts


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
        if len(picks) == len(step.options or []):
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


def matching_rule(step: SAMInterviewSpecStep, outcome: Outcome) -> Optional[SAMInterviewSpecRule]:
    """
    Return the first of a step's rules that matches an answer.

    :param step: The step that was answered.
    :param outcome: What the answer means.
    :returns: The rule, or None if none matches.
    """
    for rule in step.next:
        if rule.when is None:
            return rule
        for answer in outcome.answers:
            if answer in rule.when:
                return rule
    return None


def next_step_name(interview: Interview, step: SAMInterviewSpecStep, outcome: Outcome) -> str:
    """
    Return the name of the step that follows an answer.

    The first of the step's rules that matches the answer decides: a rule without ``when`` matches every answer, and a
    rule with one matches an answer that it names. Without a rule that matches, the following step of the list comes
    next, and the last step of the list finishes the Interview.

    :param interview: The Interview.
    :param step: The step that was answered.
    :param outcome: What the answer means.
    :returns: The next step's name, or ``end``.
    """
    rule = matching_rule(step, outcome)
    if rule is not None:
        return rule.goTo
    names = [each.name for each in steps_of(interview)]
    position = names.index(step.name)
    is_last = position == len(names) - 1
    if is_last:
        return END
    return names[position + 1]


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


__all__ = [
    "Outcome",
    "choice_outcome",
    "first_step",
    "graded_outcome",
    "matching_rule",
    "next_step_name",
    "passed",
    "picked_options",
    "rating_outcome",
    "step_named",
    "steps_of",
]
